import { describe, it, expect, vi, beforeEach } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { renderHook, waitFor } from "@testing-library/react";
import { CalculationEngine, summarizeDiscountBeforeTax } from "./calculation-engine";

// UK Part B, B2: with the tenant's billing.discount_before_tax flag on (the billing configuration response carries it
// as discount_before_tax), the document discount reduces each line before tax, as the server calculates it. Off:
// exactly as before.

const loadConfig = vi.fn();
vi.mock("../../../service/billingConfigCache", () => ({ loadGlobalBillingConfig: () => loadConfig() }));
// eslint-disable-next-line import/first
import useDiscountBeforeTax from "./useDiscountBeforeTax";

const line = (price, tax = 20, disc = 0, inclusive = false) => ({
  quantity: 1, unit_price: price, tax_percentage: tax, discount_percentage: disc, is_tax_inclusive: inclusive,
});

const CASES = [
  ["two lines", [line(60), line(40)], 10, 90, 18, 108],
  ["inclusive", [line(120, 20, 0, true)], 10, 90, 18, 108],
  ["mixed rates", [line(100), line(100, 0)], 10, 180, 18, 198],
  ["line then document", [line(100, 20, 10)], 10, 81, 16.2, 97.2],
  ["full discount", [line(100)], 100, 0, 0, 0],
];

describe("calculation engine, discount before tax", () => {
  it.each(CASES)("%s: flag on charges tax on the discounted amount", (_n, items, pct, net, vat, total) => {
    const doc = summarizeDiscountBeforeTax(items, pct);
    expect(doc.net).toBeCloseTo(net, 2);
    expect(doc.tax).toBeCloseTo(vat, 2);
    expect(doc.total).toBeCloseTo(total, 2);
    const t = CalculationEngine.calculateInvoiceTotals(items, pct, 5, -0.2, { discountBeforeTax: true });
    expect(t.tax).toBeCloseTo(vat, 2);
    expect(t.grandTotal).toBeCloseTo(total + 5 - 0.2, 2);                     // shipping and round off added after
  });

  it("the document discount is line discounts plus the difference of the nets", () => {
    const doc = summarizeDiscountBeforeTax([line(100, 20, 10), line(50)], 10);
    expect(doc.lineDiscount).toBeCloseTo(10, 2);
    expect(doc.documentDiscount).toBeCloseTo(14, 2);
    expect(doc.discount).toBeCloseTo(24, 2);
    expect(doc.lines.map((l) => l.tax)).toEqual([16.2, 9]);
  });

  it("flag off (and no options) keeps today's figures", () => {
    const items = [line(60), line(40)];
    const before = CalculationEngine.calculateInvoiceTotals(items, 10, 0, 0);
    expect(before.tax).toBeCloseTo(20, 2);
    expect(before.grandTotal).toBeCloseTo(110, 2);
    expect(CalculationEngine.calculateInvoiceTotals(items, 10, 0, 0, { discountBeforeTax: false })).toEqual(before);
    expect(CalculationEngine.calculateInvoiceTotals(items, 10, 0, 0, {})).toEqual(before);
  });
});

describe("useDiscountBeforeTax", () => {
  beforeEach(() => { loadConfig.mockReset(); });
  it("is true only when the configuration says so", async () => {
    loadConfig.mockResolvedValue({ discount_before_tax: true });
    const on = renderHook(() => useDiscountBeforeTax());
    await waitFor(() => expect(on.result.current).toBe(true));
    loadConfig.mockResolvedValue({});
    const off = renderHook(() => useDiscountBeforeTax());
    await new Promise((r) => setTimeout(r, 0));
    expect(off.result.current).toBe(false);
  });
  it("is false while the configuration is loading, and a load error is swallowed (server default: off)", async () => {
    loadConfig.mockImplementation(() => new Promise(() => {}));
    const r = renderHook(() => useDiscountBeforeTax());
    await new Promise((res) => setTimeout(res, 0));
    expect(r.result.current).toBe(false);
    expect(read("./useDiscountBeforeTax.js")).toMatch(/\.catch\(\(\) => \{\}\)/);
  });
  it("a loader that fails (rejects or throws) leaves it false", async () => {
    for (const impl of [() => Promise.reject(new Error("offline")), () => { throw new TypeError("no getConfig"); }]) {
      loadConfig.mockImplementation(impl);
      const r = renderHook(() => useDiscountBeforeTax());
      await new Promise((res) => setTimeout(res, 0));
      expect(r.result.current).toBe(false);
    }
  });
});

// The screens are multi-step forms, so (as in create-invoice-wizard.roundoff.b3.test.jsx) the wiring is pinned
// statically and the arithmetic is tested above.
const read = (p) => fs.readFileSync(path.resolve(__dirname, p), "utf8");

describe("screens preview the totals the server will calculate", () => {
  it("the invoice wizard passes the configuration flag to the engine", () => {
    const src = read("../invoicing/create-invoice-wizard.jsx");
    expect(src).toMatch(/calculateInvoiceTotals\(lineItems, form\.discount_percentage, shippingAmount, roundOff,\s*\{ discountBeforeTax: Boolean\(orgSettings && orgSettings\.discount_before_tax\),\s*discountOnEntered: orgSettings\?\.document_prefs_applied === false \}\)/);
  });
  it.each(["../quotations/quotation-create.jsx", "../contracts/contract-create.jsx", "../quotations/quotation-list.jsx"])(
    "%s uses the flag", (p) => {
      const src = read(p);
      expect(src).toMatch(/const discountBeforeTax = useDiscountBeforeTax\(\);/);
      expect(src).toMatch(/if \(discountBeforeTax\) \{\s*\/\/ UK Part B, B2/);
      expect(src).toMatch(/summarizeDiscountBeforeTax\(/);
    });
});
