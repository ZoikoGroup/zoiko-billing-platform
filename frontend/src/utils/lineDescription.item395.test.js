import { expect, it } from "vitest";
import { lineDescription } from "./lineDescription";

it("395: the Invoice description, else the Description, else the name", () => {
  const p = { name: "Booster", description: "Internal note", invoice_description: "For the customer" };
  expect(lineDescription(p)).toBe("For the customer");
  expect(lineDescription({ ...p, invoice_description: "  " })).toBe("Internal note");
  expect(lineDescription({ ...p, invoice_description: null })).toBe("Internal note");
  expect(lineDescription({ name: "Booster" })).toBe("Booster");
  expect(lineDescription(null)).toBe("");
});

it("395: every form that turns a product into a line uses it", () => {
  const files = import.meta.glob("../modules/billing/{invoicing,quotations,contracts,subscriptions}/*.jsx", { query: "?raw", import: "default", eager: true });
  const pages = Object.entries(files).filter(([path]) => !path.includes(".test."));
  expect(pages.length).toBeGreaterThan(5);
  expect(pages.filter(([, text]) => /description: (\w+)\.description \|\| \1\.name\b/.test(text)).map(([path]) => path)).toEqual([]);
  expect(pages.filter(([, text]) => /description: lineDescription\(/.test(text))).toHaveLength(5);
});
