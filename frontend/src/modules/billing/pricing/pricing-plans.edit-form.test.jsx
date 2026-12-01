import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Edit Pricing Plan: every field is prefilled (incl. currency and price), the
// currency is sent on save, the category shows a name, and Tiered is gone.

const { pricingApi, productApi } = vi.hoisted(() => ({
  pricingApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), activate: vi.fn(), deactivate: vi.fn(), listTiers: vi.fn(), addTier: vi.fn() },
  productApi: { list: vi.fn(), get: vi.fn(), listCategories: vi.fn() },
}));
vi.mock("../../../service/billingService", () => ({ pricingApi, productApi }));
vi.mock("../../../service/billingConfigCache", async (importOriginal) => ({
  ...(await importOriginal()),
  loadGlobalBillingConfig: vi.fn(() => Promise.resolve({})),
}));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: () => <div />,
}));

import PricingPlansPage from "./pricing-plans";

// An INR plan on an AED product, as the API returns it (unit_price, no `price`).
const PRODUCT = { id: 3, name: "Widget", default_price: 99, currency: "AED", billing_frequency: "monthly", category_id: 30, product_type: "service" };
const PLAN = { id: 21, name: "abc", product_id: 3, pricing_model: "flat", unit_price: "1500.0000", currency: "INR", billing_period: "monthly",
  trial_days: 10, setup_fee: "0.00", flat_fee: "0.00", min_quantity: 1, max_quantity: null, effective_from: "2026-12-01", effective_to: null, is_active: true, status: "active" };

beforeEach(() => {
  vi.clearAllMocks();
  pricingApi.list.mockResolvedValue({ items: [PLAN], total: 1 });
  pricingApi.update.mockResolvedValue({ ...PLAN });
  productApi.list.mockResolvedValue({ items: [PRODUCT] });
  productApi.get.mockResolvedValue(PRODUCT);
  productApi.listCategories.mockResolvedValue({ items: [{ id: 30, name: "Hosting" }] });
});
afterEach(() => cleanup());

async function openEdit() {
  render(<MemoryRouter><PricingPlansPage /></MemoryRouter>);
  await screen.findByText("abc");
  fireEvent.click((await screen.findAllByRole("button", { name: /edit/i }))[0]);
  return screen.findByRole("dialog");
}

describe("Edit Pricing Plan form", () => {
  it("prefills price, trial days and the plan's own currency (INR, not AED or the product's)", async () => {
    const dialog = await openEdit();
    expect(within(dialog).getByLabelText("Unit Price *")).toHaveValue(1500);
    expect(within(dialog).getByLabelText("Trial Days")).toHaveValue(10);
    expect(within(dialog).getByLabelText("Currency")).toHaveValue("INR");
  });

  it("saves the changed currency and keeps the price", async () => {
    const dialog = await openEdit();
    fireEvent.change(within(dialog).getByLabelText("Currency"), { target: { value: "USD" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    await waitFor(() => expect(pricingApi.update).toHaveBeenCalledTimes(1));
    expect(pricingApi.update).toHaveBeenCalledWith(21, expect.objectContaining({ currency: "USD", unit_price: 1500, trial_days: 10 }));
  });

  it("shows the category name, not its id", async () => {
    const dialog = await openEdit();
    await waitFor(() => expect(within(dialog).getByText(/Category: Hosting/)).toBeInTheDocument());
    expect(within(dialog).queryByText(/Category: 30/)).not.toBeInTheDocument();
  });

  it("offers Flat / Per Unit / Volume / Graduated (no Tiered) with a worked example", async () => {
    const dialog = await openEdit();
    for (const name of ["Flat Rate", "Per Unit", "Volume", "Graduated"]) expect(within(dialog).getByRole("button", { name })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Tiered" })).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Volume" }));
    expect(within(dialog).getByTestId("pricing-model-help")).toHaveTextContent("15 × ₹80 = ₹1,200");
    fireEvent.click(within(dialog).getByRole("button", { name: "Graduated" }));
    expect(within(dialog).getByTestId("pricing-model-help")).toHaveTextContent("10 × ₹100 + 5 × ₹80 = ₹1,400");
  });
});
