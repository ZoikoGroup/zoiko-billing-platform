// Item 394: prices that include VAT. The line column, the totals and the words of the wizard's Preview and Review steps.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";

const estimateInvoice = vi.fn();
vi.mock("../../../service/billingService", () => ({ governedTaxApi: { estimateInvoice: (...a) => estimateInvoice(...a) } }));

import InvoicePDFPreview from "./invoice-pdf-preview";
import { useTaxEstimate } from "../tax/tax-estimate";
import { CalculationEngine } from "../utils/calculation-engine";
import { allInclusive, mixedPrices, withLineFinancials } from "./invoice-line-items";

const line = (price, inclusive = true, over = {}) => ({ product_id: 1, description: `Booster ${price}`, quantity: 1, unit_price: price,
  discount_percentage: 0, tax_percentage: 20, is_tax_inclusive: inclusive, ...over });
const totals = (lines, options = {}) => {
  const t = CalculationEngine.calculateInvoiceTotals(lines, 0, 0, 0, options);
  return [t.subtotal, t.tax, t.grandTotal].map((v) => v.toFixed(2));
};

describe("the wizard's own arithmetic", () => {
  it.each([
    [[19.79], true, ["16.49", "3.30", "19.79"]],
    [[17.81], true, ["14.84", "2.97", "17.81"]],
    [[19.79, 17.81], true, ["31.33", "6.27", "37.60"]],
    [[19.79, 17.81], false, ["37.60", "7.52", "45.12"]],
    [[0.05], true, ["0.04", "0.01", "0.05"]],
    [[17.81, 17.81, 17.81, 17.81, 17.81], true, ["74.20", "14.85", "89.05"]],
  ])("%j including VAT: %s", (prices, inclusive, expected) => {
    const lines = prices.map((p) => line(p, inclusive));
    expect(totals(lines)).toEqual(expected);
    expect(totals(lines, { discountBeforeTax: true })).toEqual(expected);
  });

  it("a line that includes VAT keeps its price as the amount; one that doesn't gets VAT on top", () => {
    expect(withLineFinancials(line(19.79)).total).toBeCloseTo(19.79, 2);
    expect(withLineFinancials(line(19.79)).tax_amount).toBeCloseTo(3.3, 2);
    expect(withLineFinancials(line(19.79, false)).total).toBeCloseTo(23.75, 2);
  });

  it("every line follows its own product; mixed prices are named", () => {
    expect(totals([line(19.79), line(17.81, false)])).toEqual(["34.30", "6.86", "41.16"]);
    expect(allInclusive([line(1), line(2, false)])).toBe(false);
    expect(allInclusive([])).toBe(false);
    expect(mixedPrices([line(1), line(2)])).toBeNull();
    const said = mixedPrices([line(19.79), line(17.81, false)]);
    expect(said).toMatch(/^Some prices include VAT and others don't/);
    expect(said).toContain("Including VAT: Booster 19.79.");
    expect(said).toContain("Not including VAT: Booster 17.81.");
  });
});

const TWO = [line(19.79, true, { tax_percentage: 0 }), line(17.81, true, { tax_percentage: 0 })];
function Preview({ lines = TWO }) {
  const estimate = useTaxEstimate({ customer_id: 1, seller_entity_id: 2, items: lines }, lines.map((_, i) => i));
  return <InvoicePDFPreview form={{ currency: "GBP" }} lineItems={lines} totals={{ subtotal: 37.6, total: 37.6 }} orgSettings={{}}
    seller={{ id: 2, legal_name: "Example Mobile Ltd", country_code: "GB" }} governed estimate={estimate} customerName="Example Buyer" />;
}

describe("the wizard's Preview on automatic VAT", () => {
  beforeEach(() => { estimateInvoice.mockReset(); });
  afterEach(cleanup);

  it("shows the server's figure on every line and £31.33 / £6.27 / £37.60", async () => {
    estimateInvoice.mockResolvedValue({ action: "estimated",
      totals: { subtotal: "31.33", discount_amount: "0.00", total_excluding_tax: "31.33", tax_amount: "6.27", total_amount: "37.60" },
      lines: [{ line_number: 1, rate: "20", taxable: "16.49", tax_amount: "3.30", line_total: "19.79" },
              { line_number: 2, rate: "20", taxable: "14.84", tax_amount: "2.97", line_total: "17.81" }] });
    render(<Preview />);
    await waitFor(() => expect(screen.getByTestId("governed-net")).toHaveTextContent("Total excluding VAT£31.33"));
    expect(screen.getByTestId("governed-vat-note")).toHaveTextContent("£6.27");
    expect(screen.getByTestId("governed-total")).toHaveTextContent("£37.60");
    expect(screen.getByTestId("preview-line-amount-0")).toHaveTextContent(/^£19\.79$/);
    expect(screen.getByTestId("preview-line-amount-1")).toHaveTextContent(/^£17\.81$/);
    expect(document.body.textContent).not.toMatch(/23\.75|21\.37|Subtotal/);
    expect(screen.getByTestId("prices-include-tax")).toHaveTextContent("Prices include VAT");
    expect(within(screen.getByRole("table")).getAllByRole("columnheader").map((h) => h.textContent))
      .toEqual(["#", "Description", "Qty", "Rate", "VAT %", "Net", "VAT", "Amount"]);
    const cells = within(screen.getAllByRole("row")[1]).getAllByRole("cell");
    expect(cells.at(-3)).toHaveTextContent("£16.49");
    expect(cells.at(-2)).toHaveTextContent("£3.30");
  });

  it("never calls a price that includes VAT a total excluding VAT while the VAT is held", async () => {
    estimateInvoice.mockResolvedValue({ action: "held", totals: null, lines: [], reason: "No tax code", next_steps: "Set it" });
    render(<Preview />);
    await waitFor(() => expect(estimateInvoice).toHaveBeenCalled());
    expect(screen.getByTestId("governed-net")).not.toHaveTextContent("37.60");
    expect(screen.queryByTestId("governed-subtotal")).toBeNull();
  });
});
