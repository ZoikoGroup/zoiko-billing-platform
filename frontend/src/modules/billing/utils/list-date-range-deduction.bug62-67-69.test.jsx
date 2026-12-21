import { describe, it, expect } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useListDateRange, LIST_DATE_RANGE_OPTIONS, useBillingDateRange } from "./DateRangeContext";
import { deductionSign } from "../../../utils/billing-helpers";

describe("BUG-62 deductionSign", () => {
  it("adds a minus only to a deduction above zero", () => {
    expect(deductionSign(0)).toBe("");
    expect(deductionSign("0.00")).toBe("");
    expect(deductionSign(null)).toBe("");
    expect(deductionSign(undefined)).toBe("");
    expect(deductionSign("12.50")).toBe("-");
    expect(deductionSign(5)).toBe("-");
  });

  it("no page hard-codes a minus in front of a money value", () => {
    const files = ["../contracts/contract-detail.jsx", "../invoicing/credit-note-detail.jsx", "../invoicing/invoice-detail.jsx",
      "../quotations/quotation-detail.jsx", "../../../pages/PublicInvoicePage.jsx"];
    for (const f of files) {
      const src = readFileSync(resolve(__dirname, f), "utf8");
      expect(src, f).not.toMatch(/>-\{(formatDisplayCurrency|fmtCcy|money)\(/);
    }
  });
});

describe("BUG-67 list pages start on All Time", () => {
  it("has no date bounds until the user picks a range, whatever the dashboards chose", () => {
    const dash = renderHook(() => useBillingDateRange());
    act(() => dash.result.current.setRange("today"));        // a dashboard filter ...
    const { result } = renderHook(() => useListDateRange());
    expect(result.current.range).toBe("all_time");             // ... does not reach the list
    expect(result.current.dateRange).toEqual({ date_from: undefined, date_to: undefined });
    act(() => result.current.setRange("today"));
    expect(result.current.dateRange.date_from).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    act(() => result.current.reset());
    expect(result.current.range).toBe("all_time");
    expect(LIST_DATE_RANGE_OPTIONS[0]).toEqual({ value: "all_time", label: "All Time" });
  });

  it("is used by the contract, payment, quotation and subscription lists", () => {
    for (const f of ["../contracts/contract-list.jsx", "../payments/payment-list.jsx", "../quotations/quotation-list.jsx",
      "../subscriptions/subscription-list.jsx"]) {
      const src = readFileSync(resolve(__dirname, f), "utf8");
      expect(src, f).toContain("useListDateRange()");
      expect(src, f).not.toContain("useBillingDateRange()");
    }
  });
});

describe("BUG-69 one password eye", () => {
  it("hides the browser's own reveal button", () => {
    const css = readFileSync(resolve(__dirname, "../../../index.css"), "utf8");
    expect(css).toMatch(/input\[type="password"\]::-ms-reveal/);
  });
});

describe("BUG-10 tab bars", () => {
  it("never show a vertical scrollbar on a sideways-scrolling tab bar", () => {
    const css = readFileSync(resolve(__dirname, "../../../index.css"), "utf8");
    expect(css).toMatch(/\[role="tablist"\]\.overflow-x-auto:not\(\[aria-orientation="vertical"\]\) \{\s*overflow-y: hidden;/);
  });
});
