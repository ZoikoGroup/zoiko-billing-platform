// BUG-15: picking a product must always give the user a usable line, even when
// the live price lookup fails or there is no stored exchange rate.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({
  create: vi.fn(), addItems: vi.fn(), listByProduct: vi.fn(), resolvePrice: vi.fn(), ratePair: vi.fn(),
}));

vi.mock("../../../service/billingService", () => ({
  quoteApi: { create: api.create, addItems: api.addItems, recalculate: vi.fn().mockResolvedValue({}), send: vi.fn() },
  customerApi: {
    search: vi.fn().mockResolvedValue([{ id: 7, display_name: "Helix Biotech", email: "h@example.com" }]),
    get: vi.fn().mockResolvedValue({ id: 7, display_name: "Helix Biotech", email: "h@example.com", currency: "USD" }),
  },
  productApi: { list: vi.fn().mockResolvedValue([]), get: vi.fn(), listCategories: vi.fn().mockResolvedValue([]) },
  pricingApi: { listByProduct: api.listByProduct, resolvePrice: api.resolvePrice },
  settingsApi: { get: vi.fn().mockResolvedValue({ default_currency: "USD" }), getExchangeRatePair: api.ratePair },
}));

// The picker itself is covered elsewhere; here it just hands back one product.
const picked = vi.hoisted(() => ({ product: null }));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: () => null,
  BulkProductPickerModal: ({ onAdd, onAddSelected, onConfirm }) => (
    <button onClick={() => (onAdd || onAddSelected || onConfirm)([{ ...picked.product, quantity: 2 }])}>pick product</button>
  ),
}));

import QuotationCreateWizardPage from "./quotation-create";

const KEYBOARD = { id: 70, name: "Mechanical Keyboard", default_price: "2490", currency: "USD" };
const next = () => fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
const unitPrice = () => screen.getByText("Unit Price *").parentElement.querySelector("input");
const apiError = (status, message) => Object.assign(new Error(message), { status });

async function pickProduct(product) {
  picked.product = product;
  render(<MemoryRouter><QuotationCreateWizardPage /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText(/search customer by name/i), { target: { value: "Helix" } });
  fireEvent.click(await screen.findByRole("button", { name: /Helix Biotech/ }, { timeout: 5000 }));
  await screen.findByText("h@example.com • USD");
  next();
  await screen.findByText("Subject");
  next();
  fireEvent.click(await screen.findByText("pick product"));
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  api.create.mockResolvedValue({ id: 42 });
  api.addItems.mockResolvedValue({});
  api.listByProduct.mockResolvedValue([]);
  api.ratePair.mockRejectedValue(new Error("no rate"));
});

describe("Quotation create - adding a product (BUG-15)", () => {
  it("395: the line starts with the Invoice description, and what the person types is what is saved", async () => {
    api.resolvePrice.mockRejectedValue(apiError(500, "x"));
    await pickProduct({ ...KEYBOARD, description: "Internal, pending sign-off", invoice_description: "Keyboard for the customer" });
    const box = await screen.findByDisplayValue("Keyboard for the customer");
    expect(screen.queryByDisplayValue(/pending sign-off/)).toBeNull();
    fireEvent.change(box, { target: { value: "My own words" } });
    next(); next(); next();
    await screen.findByText("Finalize Quotation");
    fireEvent.click(screen.getByRole("button", { name: "Save & Send" }));
    await waitFor(() => expect(api.addItems).toHaveBeenCalledWith(42, [expect.objectContaining({ description: "My own words" })]));
  });

  it("adds the product at its catalog price when the price lookup fails, and saves that price", async () => {
    api.resolvePrice.mockRejectedValue(apiError(500, "Something went wrong on the server. Please try again later."));
    await pickProduct(KEYBOARD);
    expect(await screen.findByText(/Added Mechanical Keyboard, but live pricing isn't available/)).toBeInTheDocument();
    expect(screen.queryByText(/Could not add/)).toBeNull();
    expect(unitPrice()).toHaveValue(2490);

    fireEvent.change(unitPrice(), { target: { value: "2000" } });
    next(); next(); next();
    await screen.findByText("Finalize Quotation");
    fireEvent.click(screen.getByRole("button", { name: "Save & Send" }));
    await waitFor(() => expect(api.addItems).toHaveBeenCalledWith(42, [
      expect.objectContaining({ product_id: 70, quantity: 2, unit_price: 2000, price_source: "negotiated" }),
    ]));
  });

  it("asks for a price when it can't be converted to the quote currency", async () => {
    api.resolvePrice.mockRejectedValue(apiError(422, "We couldn't work out this product's price."));
    await pickProduct({ ...KEYBOARD, currency: "INR" });
    expect(await screen.findByText(/Enter a unit price for Mechanical Keyboard. No price is available in USD/)).toBeInTheDocument();
    expect(unitPrice()).toHaveValue(0);
  });

  it("converts with a live rate when the server had no stored rate, never 1:1", async () => {
    api.ratePair.mockResolvedValue({ rate: 0.0125 });
    api.resolvePrice.mockResolvedValue({
      resolved_price: "2490.0000", base_price: "2490", currency: "USD", price_source: "catalog",
      pricing_details: { fx: { from: "INR", to: "USD", rate: 1, missing: true } },
    });
    await pickProduct({ ...KEYBOARD, currency: "INR" });
    await waitFor(() => expect(unitPrice()).toHaveValue(31.13));
    expect(api.ratePair).toHaveBeenCalledWith("INR", "USD");
  });

  it("still reports a product that no longer exists", async () => {
    api.resolvePrice.mockRejectedValue(apiError(404, "Product with id '70' not found"));
    await pickProduct(KEYBOARD);
    expect(await screen.findByText(/Could not add 1 product: Mechanical Keyboard \(Product with id '70' not found\)/)).toBeInTheDocument();
  });
});
