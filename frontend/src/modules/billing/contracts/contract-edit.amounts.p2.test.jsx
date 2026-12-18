import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// Part 2 (next release): contract line unit price follows the contract currency; Save is blocked on too many decimals.

const m = vi.hoisted(() => ({ get: vi.fn(), getItems: vi.fn(), update: vi.fn(), setItems: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  contractApi: { get: (...a) => m.get(...a), getItems: (...a) => m.getItems(...a), update: (...a) => m.update(...a), setItems: (...a) => m.setItems(...a), createAmendment: vi.fn() },
  productApi: { list: () => Promise.resolve([]) },
  pricingApi: { listByProduct: vi.fn(), resolvePrice: vi.fn() },
  settingsApi: { get: () => Promise.resolve({ default_currency: "USD" }) },
}));

import ContractEditPage from "./contract-edit";

const CASES = [["JPY", "1", "10.5", "10", /whole number for JPY/], ["GBP", "0.01", "1.005", "1.25", /at most 2 decimal places for GBP/], ["KWD", "0.001", "1.2345", "1.250", /at most 3 decimal places for KWD/]];

beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); m.setItems.mockResolvedValue({}); });
afterEach(() => cleanup());

async function open(currency) {
  m.get.mockResolvedValue({ id: 5, contract_name: "Acme MSA", contract_number: "CON-0005", status: "draft", start_date: "2026-01-01", end_date: "2030-12-31", currency, terms: "Net 30" });
  m.getItems.mockResolvedValue([{ id: 11, line_number: 1, description: "Support", quantity: 2, unit_price: 500, discount_percentage: 0, tax_percentage: 0 }]);
  render(
    <MemoryRouter initialEntries={["/billing/contracts/5/edit"]}>
      <Routes>
        <Route path="/billing/contracts/:id/edit" element={<ContractEditPage />} />
        <Route path="/billing/contracts/:id" element={<p>Contract detail</p>} />
      </Routes>
    </MemoryRouter>
  );
  await screen.findByText("Edit Acme MSA");
  return screen.getAllByRole("spinbutton").find((i) => i.value === "500");
}

describe.each(CASES)("contract line unit price in %s", (currency, step, tooFine, fine, message) => {
  it("takes its step from the contract currency", async () => {
    const price = await open(currency);
    expect(price).toHaveAttribute("step", step);
    expect(price).toHaveAttribute("min", "0");
  });

  it("Save is blocked with the message and no API call; a valid price saves", async () => {
    const price = await open(currency);
    fireEvent.change(price, { target: { value: tooFine } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/ }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();
    expect(m.setItems).not.toHaveBeenCalled();
    fireEvent.change(screen.getAllByRole("spinbutton").find((i) => i.value === tooFine), { target: { value: fine } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/ }));
    await waitFor(() => expect(m.setItems).toHaveBeenCalledTimes(1));
    expect(Number(m.setItems.mock.calls[0][1].items[0].unit_price)).toBe(Number(fine));
  });
});
