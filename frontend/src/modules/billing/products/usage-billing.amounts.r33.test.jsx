import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: usage meter form: the unit price is stored as the product's default price (money in the meter's currency).

const m = vi.hoisted(() => ({ usage: vi.fn(), prodList: vi.fn(), create: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  productApi: {
    list: (...a) => m.prodList(...a), listUsageBillable: (...a) => m.usage(...a),
    create: (...a) => m.create(...a), listCategories: () => Promise.resolve([]), update: vi.fn(), bulkStatus: vi.fn(),
  },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "USD" }), get: () => Promise.resolve({}) },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children, actions }) => <div><h1>{title}</h1>{actions}{children}</div> }));

import UsageBillingPage from "./usage-billing";

const METER = { id: 1, name: "API Calls", code: "API", status: "active", default_price: "0.01", currency: "USD", billing_frequency: "usage_based", unit_label: "call", created_at: "2026-01-01T15:00:00Z" };
const fieldIn = (dialog, label) => within(dialog).getByText(label).parentElement.querySelector("input, select, textarea");

beforeEach(() => {
  vi.clearAllMocks();
  m.usage.mockResolvedValue({ items: [METER] });
  m.prodList.mockResolvedValue({ items: [] });
  m.create.mockResolvedValue({ id: 2 });
});
afterEach(() => cleanup());

async function openCreate(currency) {
  render(<MemoryRouter><UsageBillingPage /></MemoryRouter>);
  await screen.findByText("API Calls");
  fireEvent.click(screen.getAllByRole("button", { name: "New per-unit product" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "New per-unit product" });
  fireEvent.change(fieldIn(dialog, "Currency"), { target: { value: currency } });
  fireEvent.change(fieldIn(dialog, "Meter Name *"), { target: { value: "Storage GB" } });
  return dialog;
}

describe.each([["KWD", "0.001", "0.2555", "0.255"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "0.255", "0.25"]])("usage meter price in %s", (currency, step, tooFine, fine) => {
  it(`uses step ${step}`, async () => {
    const dialog = await openCreate(currency);
    expect(fieldIn(dialog, "Unit Price *")).toHaveAttribute("step", step);
  });

  it("refuses too many decimals and sends a valid price", async () => {
    const dialog = await openCreate(currency);
    fireEvent.change(fieldIn(dialog, "Unit Price *"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "New per-unit product" }));
    expect(await within(dialog).findByText(new RegExp(`Unit price .* for ${currency}`))).toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(fieldIn(dialog, "Unit Price *"), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "New per-unit product" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ currency, default_price: Number(fine) });
  });
});
