import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: product pricing plans: price is a rate (4 decimals); setup fee and tier flat fee follow the product's currency.

const m = vi.hoisted(() => ({ planList: vi.fn(), prodList: vi.fn(), create: vi.fn(), listTiers: vi.fn(), addTier: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  pricingApi: {
    list: (...a) => m.planList(...a), create: (...a) => m.create(...a),
    listTiers: (...a) => m.listTiers(...a), addTier: (...a) => m.addTier(...a),
    update: vi.fn(), deactivate: vi.fn(), removeTier: vi.fn(),
  },
  productApi: { list: (...a) => m.prodList(...a), listCategories: () => Promise.resolve([]) },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "USD" }), get: () => Promise.resolve({}) },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children, actions }) => <div><h1>{title}</h1>{actions}{children}</div> }));
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

import ProductPricingPlansPage from "./pricing-plans";

const PLAN = { id: 9, name: "Volume Gold", plan_type: "tiered", price: 5, billing_interval: "monthly", status: "active", product_id: 7 };
const fieldIn = (dialog, label) => within(dialog).getByText(label).parentElement.querySelector("input, select");

const setup = async (currency) => {
  m.planList.mockResolvedValue({ items: [PLAN], total: 1 });
  m.prodList.mockResolvedValue({ items: [{ id: 7, name: "Widget Pro", currency }] });
  m.create.mockResolvedValue({ id: 10 });
  m.listTiers.mockResolvedValue([]);
  m.addTier.mockResolvedValue({ id: 1 });
  render(<MemoryRouter><ProductPricingPlansPage /></MemoryRouter>);
  await screen.findAllByText("Volume Gold");
};

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

async function openNewPlan() {
  fireEvent.click(screen.getAllByRole("button", { name: "Add Plan" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "New Pricing Plan" });
  fireEvent.change(fieldIn(dialog, "Name *"), { target: { value: "Starter" } });
  fireEvent.change(within(dialog).getByRole("searchbox", { name: /search products/i }), { target: { value: "Widget" } });
  fireEvent.click(await within(dialog).findByRole("option", { name: /Widget Pro/ }));
  return dialog;
}

describe.each([["KWD", "0.001", "1.2345", "1.250"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("product plan in %s", (currency, step, tooFine, fine) => {
  it(`setup fee uses step ${step}; price keeps the 4-decimal rate step`, async () => {
    await setup(currency);
    const dialog = await openNewPlan();
    expect(fieldIn(dialog, "Setup Fee")).toHaveAttribute("step", step);
    expect(fieldIn(dialog, "Price *")).toHaveAttribute("step", "0.0001");
  });

  it("refuses a setup fee with too many decimals and saves a valid one", async () => {
    await setup(currency);
    const dialog = await openNewPlan();
    fireEvent.change(fieldIn(dialog, "Price *"), { target: { value: "5" } });
    fireEvent.change(fieldIn(dialog, "Setup Fee"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create Plan" }));
    expect(await within(dialog).findByText(new RegExp(`Setup fee .* for ${currency}`))).toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(fieldIn(dialog, "Setup Fee"), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create Plan" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ setup_fee: Number(fine) });
  });

  it("tier flat fee uses the plan's currency decimals and a too-fine fee is refused", async () => {
    await setup(currency);
    fireEvent.click(screen.getByRole("button", { name: "Table view" }));
    fireEvent.click(await screen.findByRole("button", { name: "Tiers" }));
    const dialog = await screen.findByRole("dialog", { name: "Pricing Tiers" });
    expect(within(dialog).getByPlaceholderText("Flat fee")).toHaveAttribute("step", step);
    expect(within(dialog).getByPlaceholderText("Price")).toHaveAttribute("step", "0.0001");
    fireEvent.change(within(dialog).getByPlaceholderText("From"), { target: { value: "1" } });
    fireEvent.change(within(dialog).getByPlaceholderText("Price"), { target: { value: "2" } });
    fireEvent.change(within(dialog).getByPlaceholderText("Flat fee"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(await within(dialog).findByText(new RegExp(`Tier flat fee .* for ${currency}`))).toBeInTheDocument();
    expect(m.addTier).not.toHaveBeenCalled();
  });
});
