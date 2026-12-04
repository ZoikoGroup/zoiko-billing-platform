import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: tier form: unit price is a rate (4 decimals); the flat fee follows the selected plan's currency.

const m = vi.hoisted(() => ({ plan: { id: 4, name: "Pro", currency: "KWD" }, listTiers: vi.fn(), addTier: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  pricingApi: { list: () => Promise.resolve({ items: [m.plan] }), listTiers: (...a) => m.listTiers(...a), addTier: (...a) => m.addTier(...a), removeTier: vi.fn() },
}));
vi.mock("../../../service/billingConfigCache", async (orig) => ({ ...(await orig()), loadGlobalBillingConfig: () => Promise.resolve({ default_currency: "USD" }) }));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import TierManagementPage, { validateTier } from "./tier-management";

beforeEach(() => { vi.clearAllMocks(); m.listTiers.mockResolvedValue([]); m.addTier.mockResolvedValue({}); });
afterEach(() => cleanup());

async function openAdd(currency) {
  m.plan = { id: 4, name: "Pro", currency };
  render(<MemoryRouter initialEntries={["/billing/pricing/tier-management?plan_id=4"]}><TierManagementPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: /add tier/i }));
  const dialog = await screen.findByRole("dialog", { name: "Add Tier" });
  await waitFor(() => expect(screen.getByLabelText("Flat Fee")).toHaveAttribute("step", expect.any(String)));
  return dialog;
}

describe.each([["KWD", "0.001", "1.2345", "1.250"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("tier flat fee in %s", (currency, step, tooFine, fine) => {
  it(`uses step ${step}; the unit price keeps the 4-decimal rate step`, async () => {
    await openAdd(currency);
    await waitFor(() => expect(screen.getByLabelText("Flat Fee")).toHaveAttribute("step", step));
    expect(screen.getByLabelText("Unit Price *")).toHaveAttribute("step", "0.0001");
  });

  it("refuses a flat fee with too many decimals and sends a valid one", async () => {
    await openAdd(currency);
    await waitFor(() => expect(screen.getByLabelText("Flat Fee")).toHaveAttribute("step", step));
    fireEvent.change(screen.getByLabelText(/min units/i), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Unit Price *"), { target: { value: "0.0005" } });
    fireEvent.change(screen.getByLabelText("Flat Fee"), { target: { value: tooFine } });
    fireEvent.click(screen.getAllByRole("button", { name: /add tier/i }).at(-1));
    expect(await screen.findByText(new RegExp(`Flat fee .* for ${currency}`))).toBeInTheDocument();
    expect(m.addTier).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Flat Fee"), { target: { value: fine } });
    fireEvent.click(screen.getAllByRole("button", { name: /add tier/i }).at(-1));
    await waitFor(() => expect(m.addTier).toHaveBeenCalledTimes(1));
    expect(m.addTier.mock.calls[0][1]).toMatchObject({ unit_price: 0.0005, flat_fee: Number(fine) });
  });
});

it("validateTier without a currency still checks the 4-decimal rule only for the unit price", () => {
  const ok = { from_quantity: "1", to_quantity: "", unit_price: "0.0005", flat_fee: "" };
  expect(validateTier(ok, "JPY")).toBeNull();
  expect(validateTier({ ...ok, flat_fee: "2.5" }, "JPY")).toMatch(/whole number/);
  expect(validateTier({ ...ok, unit_price: "1.23456" }, "JPY")).toMatch(/unit price/i);
});
