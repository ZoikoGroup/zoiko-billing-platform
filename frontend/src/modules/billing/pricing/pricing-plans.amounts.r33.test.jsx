import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: pricing plan form: unit price is a rate (4 decimals); setup fee and flat fee follow the plan's currency.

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

const PRODUCT = { id: 3, name: "Widget", default_price: 99, currency: "USD", billing_frequency: "monthly", category_id: 30, product_type: "service" };
const planIn = (currency) => ({ id: 21, name: "abc", product_id: 3, pricing_model: "flat", unit_price: "15.0000", currency, billing_period: "monthly",
  trial_days: 10, setup_fee: "0.00", flat_fee: "0.00", min_quantity: 1, max_quantity: null, effective_from: "2026-12-01", effective_to: null, is_active: true, status: "active" });

beforeEach(() => {
  vi.clearAllMocks();
  pricingApi.update.mockResolvedValue({});
  productApi.list.mockResolvedValue({ items: [PRODUCT] });
  productApi.get.mockResolvedValue(PRODUCT);
  productApi.listCategories.mockResolvedValue({ items: [{ id: 30, name: "Hosting" }] });
});
afterEach(() => cleanup());

async function openEdit(currency) {
  pricingApi.list.mockResolvedValue({ items: [planIn(currency)], total: 1 });
  render(<MemoryRouter><PricingPlansPage /></MemoryRouter>);
  await screen.findByText("abc");
  fireEvent.click((await screen.findAllByRole("button", { name: /edit/i }))[0]);
  return screen.findByRole("dialog");
}

describe.each([["KWD", "0.001", "1.2345", "1.250"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("pricing plan in %s", (currency, step, tooFine, fine) => {
  it(`setup fee uses step ${step}; the unit price keeps the 4-decimal rate step`, async () => {
    const dialog = await openEdit(currency);
    expect(within(dialog).getByLabelText("Setup Fee")).toHaveAttribute("step", step);
    expect(within(dialog).getByLabelText("Unit Price *")).toHaveAttribute("step", "0.0001");
  });

  it("refuses a setup fee with too many decimals and saves a valid one", async () => {
    const dialog = await openEdit(currency);
    fireEvent.change(within(dialog).getByLabelText("Setup Fee"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    expect(await screen.findByText(new RegExp(`Setup fee .* for ${currency}`))).toBeInTheDocument();
    expect(pricingApi.update).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Setup Fee"), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    await waitFor(() => expect(pricingApi.update).toHaveBeenCalledTimes(1));
    expect(pricingApi.update.mock.calls[0][1]).toMatchObject({ currency, setup_fee: Number(fine) });
  });
});

it("a unit price with more than 4 decimals is refused", async () => {
  const dialog = await openEdit("KWD");
  fireEvent.change(within(dialog).getByLabelText("Unit Price *"), { target: { value: "1.23456" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
  expect(await screen.findByText(/Unit price can have at most 4 decimal places/)).toBeInTheDocument();
  expect(pricingApi.update).not.toHaveBeenCalled();
});
