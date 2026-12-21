import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { useState } from "react";
import { render, screen, fireEvent, cleanup, within, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// BUG-53: a negative tier price or flat fee must never be added to a plan.

const { pricingApi, productApi } = vi.hoisted(() => ({
  pricingApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), listTiers: vi.fn(), addTier: vi.fn() },
  productApi: { list: vi.fn(), get: vi.fn(), listCategories: vi.fn() },
}));
vi.mock("../../../service/billingService", () => ({ pricingApi, productApi }));
vi.mock("../../../service/billingConfigCache", async (importOriginal) => ({
  ...(await importOriginal()),
  loadGlobalBillingConfig: vi.fn(() => Promise.resolve({ default_currency: "INR" })),
}));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: ({ onSelect, onChange }) => <button onClick={() => (onSelect || onChange)?.({ id: 3, name: "Widget", currency: "INR" })}>pick product</button>,
}));

import TierRow, { BLANK_TIER_ROW, tierErrors } from "./tier-row";
import PricingPlansPage from "./pricing-plans";

afterEach(() => cleanup());

describe("tierErrors", () => {
  const ok = { from: "1", to: "10", price: "5", flat_fee: "" };
  it.each([
    [{ price: "-50000" }, "price", /0 or more/],
    [{ price: "-0.0001" }, "price", /0 or more/],
    [{ flat_fee: "-1" }, "flat_fee", /0 or more/],
    [{ from: "0" }, "from", /1 or more/],
    [{ from: "1.5" }, "from", /whole number/],
    [{ to: "1" }, "to", /greater than From/],
  ])("rejects %o", (patch, field, message) => {
    expect(tierErrors({ ...ok, ...patch }, "INR")[field]).toMatch(message);
  });
  it("accepts 0 and an open-ended range", () => {
    expect(tierErrors({ ...ok, to: "", price: "0", flat_fee: "0" }, "INR")).toEqual({});
  });
  it("rejects a range that overlaps an existing tier, including an open-ended one", () => {
    expect(tierErrors(ok, "INR", [{ from: 10, to: null }]).from).toMatch(/overlaps the tier 10 → ∞/);
    expect(tierErrors(ok, "INR", [{ from: 11, to: 20 }])).toEqual({});
  });
});

it("the row shows the error at the field and keeps Add disabled until it is fixed", () => {
  const onAdd = vi.fn();
  const Host = () => {
    const [v, setV] = useState({ ...BLANK_TIER_ROW, from: "1000", to: "10000" });
    return <TierRow value={v} onChange={setV} onAdd={onAdd} currency="INR" />;
  };
  render(<Host />);
  const price = screen.getByPlaceholderText("Price");
  const add = screen.getByRole("button", { name: "Add" });
  fireEvent.change(price, { target: { value: "-50000" } });
  expect(price).toHaveAccessibleDescription("Tier price must be 0 or more.");
  expect(add).toBeDisabled();
  fireEvent.change(price, { target: { value: "50" } });
  expect(add).toBeEnabled();
  fireEvent.click(add);
  expect(onAdd).toHaveBeenCalledTimes(1);
});

describe("New Pricing Plan form", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    pricingApi.list.mockResolvedValue({ items: [], total: 0 });
    productApi.list.mockResolvedValue({ items: [{ id: 3, name: "Widget", currency: "INR" }] });
    productApi.get.mockResolvedValue({ id: 3, name: "Widget", currency: "INR" });
    productApi.listCategories.mockResolvedValue({ items: [] });
  });

  async function openVolumePlan() {
    render(<MemoryRouter><PricingPlansPage /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole("button", { name: /(new|create|add).*plan/i }))[0]);
    const dialog = await screen.findByRole("dialog", { name: "New Pricing Plan" });
    fireEvent.change(within(dialog).getByLabelText(/plan name/i), { target: { value: "Vol" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "pick product" }));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Change product" })).toBeInTheDocument());
    fireEvent.click(within(dialog).getByRole("button", { name: /^Volume/ }));
    return dialog;
  }
  const type = (dialog, placeholder, value) => fireEvent.change(within(dialog).getByPlaceholderText(placeholder), { target: { value } });

  it("cannot add a negative tier, and a tier left in the row is not silently dropped", async () => {
    const dialog = await openVolumePlan();
    type(dialog, "From", "1000"); type(dialog, "To", "10000"); type(dialog, "Price", "-50000");
    expect(within(dialog).getByRole("button", { name: "Add" })).toBeDisabled();
    const submit = within(dialog).getByRole("button", { name: "Create Plan" });
    await waitFor(() => expect(submit).toBeEnabled());
    fireEvent.click(submit);
    expect(await within(dialog).findByText(/typed in but not added/i)).toBeInTheDocument();
    expect(pricingApi.create).not.toHaveBeenCalled();
  });

  it("saves valid tiers, and says so when the plan is saved but a tier is not", async () => {
    pricingApi.create.mockResolvedValue({ id: 9 });
    pricingApi.addTier.mockRejectedValue(new Error("tier refused"));
    const dialog = await openVolumePlan();
    type(dialog, "From", "1"); type(dialog, "Price", "0");
    fireEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(within(dialog).getByText(/1 → ∞ @ ₹0\.00/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Create Plan" }));
    expect(await within(dialog).findByText(/plan was created, but 1 of its 1 tiers could not be saved: tier refused/i)).toBeInTheDocument();
    expect(pricingApi.addTier).toHaveBeenCalledWith(9, { from_quantity: 1, to_quantity: null, unit_price: 0, flat_fee: 0 });
    expect(within(dialog).getByRole("button", { name: "Create Plan" })).toBeDisabled();
  });
});
