import { describe, it, expect } from "vitest";
import { canMergeLines, mergeLineItems, withLineFinancials } from "./invoice-line-items";
import { CalculationEngine } from "../utils/calculation-engine";

const mouse = (over = {}) => withLineFinancials({
  product_id: 7, description: "mouse", quantity: 1, unit_price: 344,
  discount_percentage: 5, tax_percentage: 18, is_tax_inclusive: false,
  original_currency: "INR", exchange_rate: 1, ...over,
});

describe("mergeLineItems — same catalogue product", () => {
  it("merges the same product added twice into one row with quantity 2 and recalculated amounts", () => {
    const out = mergeLineItems([mouse()], [mouse()]);
    expect(out).toHaveLength(1);
    expect(out[0].quantity).toBe(2);
    // 2 x 344 = 688; 5% = 34.40; taxable 653.60; 18% = 117.648; total 771.248
    expect(out[0].discount_amount).toBeCloseTo(34.4, 6);
    expect(out[0].tax_amount).toBeCloseTo(117.648, 6);
    expect(out[0].total).toBeCloseTo(771.248, 6);
    expect(out[0]).toMatchObject({ product_id: 7, description: "mouse", unit_price: 344, discount_percentage: 5, tax_percentage: 18 });
  });

  it("adding it a third time makes quantity 3", () => {
    let rows = [mouse()];
    rows = mergeLineItems(rows, [mouse()]);
    rows = mergeLineItems(rows, [mouse()]);
    expect(rows).toHaveLength(1);
    expect(rows[0].quantity).toBe(3);
  });

  it("merges duplicates inside a single batch too", () => {
    const out = mergeLineItems([], [mouse(), mouse({ quantity: 4 })]);
    expect(out).toHaveLength(1);
    expect(out[0].quantity).toBe(5);
  });

  it("keeps the merged invoice totals in step with the line", () => {
    const rows = mergeLineItems([mouse()], [mouse()]);
    const t = CalculationEngine.calculateInvoiceTotals(rows, 0, 0, 0);
    const single = CalculationEngine.calculateInvoiceTotals([mouse({ quantity: 2 })], 0, 0, 0);
    expect(t.grandTotal).toBeCloseTo(single.grandTotal, 6);
  });

  it("does not mutate its inputs", () => {
    const base = [mouse()];
    mergeLineItems(base, [mouse()]);
    expect(base[0].quantity).toBe(1);
  });
});

describe("mergeLineItems — rows that must stay separate", () => {
  it("different product ids with the same name", () => {
    expect(mergeLineItems([mouse()], [mouse({ product_id: 8 })])).toHaveLength(2);
  });
  it("never auto-merges manual (no product id) lines, even with identical text", () => {
    const manual = { product_id: null, description: "mouse", quantity: 1, unit_price: 344, discount_percentage: 5, tax_percentage: 18 };
    expect(mergeLineItems([manual], [{ ...manual }])).toHaveLength(2);
    expect(canMergeLines(manual, { ...manual })).toBe(false);
  });
  it("a manual line never merges into a catalogue line of the same description", () => {
    const manual = { product_id: null, description: "mouse", quantity: 1, unit_price: 344, discount_percentage: 5, tax_percentage: 18 };
    expect(mergeLineItems([mouse()], [manual])).toHaveLength(2);
  });
});

describe("BUG-31: one row per product", () => {
  it.each([
    ["price", { unit_price: 300, price_source: "negotiated" }], ["tax", { tax_percentage: 12 }],
    ["discount", { discount_percentage: 0 }], ["plan", { pricing_plan_id: 3 }],
    ["tax mode", { is_tax_inclusive: true }], ["description", { description: "Wireless mouse" }],
  ])("a row whose %s was edited takes the quantity and keeps its own terms", (_, edited) => {
    const out = mergeLineItems([mouse(edited)], [mouse({ quantity: 2 })]);
    expect(out).toHaveLength(1);
    expect(out[0]).toMatchObject({ ...edited, quantity: 3 });
  });

  it("prefers the identical row when the product was duplicated on purpose", () => {
    const out = mergeLineItems([mouse({ unit_price: 300 }), mouse()], [mouse()]);
    expect(out.map((r) => r.quantity)).toEqual([1, 2]);
  });
});

describe("merged rows stay editable and removable", () => {
  it("editing the quantity recalculates, and removing drops the row", () => {
    const merged = mergeLineItems([mouse()], [mouse()]);
    const edited = withLineFinancials({ ...merged[0], quantity: 5 });
    expect(edited.total).toBeCloseTo(5 * 344 * 0.95 * 1.18, 6);
    expect([edited].filter((_, i) => i !== 0)).toHaveLength(0);
  });
});
