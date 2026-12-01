import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Tax Pricing = product / category -> tax rate mapping, with "which rate each
// product gets" and why.

const m = vi.hoisted(() => ({ effective: vi.fn(), list: vi.fn(), set: vi.fn(), rates: vi.fn(), cats: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  taxMappingApi: { effective: (...a) => m.effective(...a), list: (...a) => m.list(...a), set: (...a) => m.set(...a) },
  taxApi: { list: (...a) => m.rates(...a) },
  productApi: { listCategories: (...a) => m.cats(...a) },
}));

import TaxPricingPage from "./tax-pricing";

beforeEach(() => {
  vi.clearAllMocks();
  m.effective.mockResolvedValue({ items: [
    { product_id: 1, name: "Hosting", code: "H", tax_percentage: 18, source: "org_default" },
    { product_id: 2, name: "Novel", code: "N", tax_percentage: 5, source: "category_mapping" },
  ] });
  m.rates.mockResolvedValue({ items: [{ id: 10, name: "GST 18%", rate: 18 }, { id: 11, name: "GST 5%", rate: 5 }] });
  m.cats.mockResolvedValue({ items: [{ id: 7, name: "Books" }] });
  m.list.mockResolvedValue([{ id: 1, category_id: 7, product_id: null, tax_rate_id: 11 }]);
  m.set.mockResolvedValue({});
});
afterEach(() => cleanup());

const renderPage = async () => {
  render(<MemoryRouter><TaxPricingPage /></MemoryRouter>);
  await screen.findByTestId("product-row-1");
};

describe("Tax Pricing", () => {
  it("shows the rate each product gets and why, with no Planned label", async () => {
    await renderPage();
    expect(within(screen.getByTestId("product-row-1")).getByText("18%")).toBeInTheDocument();
    expect(within(screen.getByTestId("product-row-1")).getByText("Default tax rate")).toBeInTheDocument();
    expect(within(screen.getByTestId("product-row-2")).getByText("5%")).toBeInTheDocument();
    expect(within(screen.getByTestId("product-row-2")).getByText("Mapped to its category")).toBeInTheDocument();
    expect(screen.queryByText(/Planned/i)).not.toBeInTheDocument();
  });

  it("maps a product and a category to a rate", async () => {
    await renderPage();
    fireEvent.change(screen.getByLabelText("Tax rate for Hosting"), { target: { value: "11" } });
    await waitFor(() => expect(m.set).toHaveBeenCalledWith({ product_id: 1, tax_rate_id: 11 }));
    fireEvent.change(screen.getByLabelText("Tax rate for category Books"), { target: { value: "" } });
    await waitFor(() => expect(m.set).toHaveBeenCalledWith({ category_id: 7, tax_rate_id: null }));
  });
});
