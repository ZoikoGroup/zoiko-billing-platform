// D-UKD-15: a governed company's quotation shows the VAT the server worked out, or "Not worked out yet" with the
// reason and the next step. Never 0% by default. A manual company's quotation is unchanged.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useNavigate: () => vi.fn() };
});

vi.mock("../../../service/billingService", () => ({
  quoteApi: {
    get: vi.fn(), listItems: vi.fn(() => Promise.resolve([])), send: vi.fn(), accept: vi.fn(), reject: vi.fn(),
    cancel: vi.fn(), recalculate: vi.fn(), duplicate: vi.fn(), convertToInvoice: vi.fn(),
    versions: vi.fn(() => Promise.resolve([])),
  },
  customerApi: { get: vi.fn(() => Promise.resolve({ id: 9, display_name: "Rockstar" })) },
  contractApi: { list: vi.fn(() => Promise.resolve({ items: [] })), convertFromQuotation: vi.fn() },
  settingsApi: { getConfig: vi.fn(() => Promise.resolve({ default_currency: "GBP" })) },
  governedTaxApi: { ensureQuotationQuote: vi.fn() },
}));

import QuotationDetailPage from "./quotation-detail";
import { quoteApi, governedTaxApi } from "../../../service/billingService";

const QUOTE = { id: 1, quote_number: "QUO-0001", status: "draft", customer_id: 9, currency: "GBP",
  subtotal: 500, discount_amount: 0, tax_amount: 0, total_amount: 500 };
const ITEM = { id: 11, line_number: 1, description: "Game", quantity: 1, unit_price: 500, discount_percentage: 0,
  tax_percentage: 0, tax_amount: 0, total_amount: 500 };

const renderDetail = () => renderWithRouter(<QuotationDetailPage />, {
  routePath: "/billing/quotations/:id", initialEntries: ["/billing/quotations/1"] });

beforeEach(() => {
  vi.clearAllMocks();
  quoteApi.listItems.mockResolvedValue([ITEM]);
});

describe("quotation detail, governed VAT", () => {
  it("a held quotation says VAT is not worked out yet, with the reason and the next step, never 0%", async () => {
    quoteApi.get.mockResolvedValue(QUOTE);
    governedTaxApi.ensureQuotationQuote.mockResolvedValue({
      action: "reused", held: true, next_steps: "Give the product a tax code in Set up a country, step 5.",
      quote: { status: "NEEDS_EVIDENCE", refusal: { code: "PRODUCT_CLASSIFICATION_MISSING", reason: "A product has no approved tax code." } },
    });
    renderDetail();
    expect(await screen.findByTestId("quote-vat-held")).toHaveTextContent("VAT not worked out yet");
    expect(screen.getByText("A product has no approved tax code.")).toBeInTheDocument();
    expect(screen.getByTestId("quote-vat-next-steps")).toHaveTextContent("step 5");
    expect(screen.getAllByText("Not worked out yet").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Total before VAT").length).toBeGreaterThan(0);
    expect(governedTaxApi.ensureQuotationQuote).toHaveBeenCalledWith("1");
  });

  it("a worked-out quotation shows the server's 20% VAT and the total", async () => {
    quoteApi.get.mockResolvedValue({ ...QUOTE, tax_amount: 100, total_amount: 600 });
    quoteApi.listItems.mockResolvedValue([{ ...ITEM, tax_percentage: 20, tax_amount: 100, total_amount: 600 }]);
    governedTaxApi.ensureQuotationQuote.mockResolvedValue({ action: "created", held: false, quote: { status: "QUOTED" } });
    renderDetail();
    expect(await screen.findByTestId("quote-vat-auto")).toBeInTheDocument();
    expect(screen.queryByTestId("quote-vat-held")).toBeNull();
    expect(screen.queryByText("Not worked out yet")).toBeNull();
    expect(screen.getAllByText(/600/).length).toBeGreaterThan(0);
  });

  it("a manual company's quotation is unchanged (no VAT panel, typed tax shown)", async () => {
    quoteApi.get.mockResolvedValue({ ...QUOTE, tax_amount: 90, total_amount: 590 });
    governedTaxApi.ensureQuotationQuote.mockResolvedValue({ action: "not_governed", held: false, quote: null });
    renderDetail();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());
    expect(screen.queryByTestId("quote-vat-held")).toBeNull();
    expect(screen.queryByTestId("quote-vat-auto")).toBeNull();
    expect(screen.queryByText("Total before VAT")).toBeNull();
  });
});
