import { describe, it, expect } from "vitest";
import { filterNavByFeatures } from "./BillingShell";

// Billing Configuration -> Advanced feature switches hide the switched-off
// feature's menu entries; with the defaults (all on) nothing disappears.

const SECTIONS = [
  { label: "Quotations", children: [{ label: "Quotation List", href: "/billing/quotations" }] },
  { label: "Contracts", children: [{ label: "Retainers", href: "/billing/retainers" }] },
  {
    label: "Payments",
    children: [
      { label: "Payment List", href: "/billing/payments" },
      { label: "Refunds", href: "/billing/refunds" },
      { label: "Refund Dashboard", href: "/billing/refunds/dashboard" },
    ],
  },
];

describe("filterNavByFeatures", () => {
  it("keeps everything with the defaults or before the config loads", () => {
    expect(filterNavByFeatures(SECTIONS, null)).toBe(SECTIONS);
    expect(filterNavByFeatures(SECTIONS, { enable_quotes: true, enable_refunds: true })).toBe(SECTIONS);
  });

  it("hides a switched-off section and switched-off entries", () => {
    const out = filterNavByFeatures(SECTIONS, { enable_quotes: false, enable_refunds: false });
    expect(out.map((s) => s.label)).toEqual(["Contracts", "Payments"]);
    expect(out.find((s) => s.label === "Payments").children.map((c) => c.label)).toEqual(["Payment List"]);
  });
});
