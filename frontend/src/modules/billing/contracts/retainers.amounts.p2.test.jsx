import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Part 2 (next release): retainer unit price follows the currency's decimals (create takes the org currency, edit the retainer's).

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), settings: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  productApi: { list: (...a) => m.list(...a), create: (...a) => m.create(...a), update: (...a) => m.update(...a), delete: vi.fn() },
  settingsApi: { get: (...a) => m.settings(...a) },
}));

import RetainersPage from "./retainers";

const CASES = [["JPY", "1", "10.5", "10", /whole number for JPY/], ["GBP", "0.01", "1.005", "1.25", /at most 2 decimal places for GBP/], ["KWD", "0.001", "1.2345", "1.250", /at most 3 decimal places for KWD/]];
const numberInput = (dialog) => dialog.querySelector('input[type="number"]');

beforeEach(() => { vi.clearAllMocks(); m.create.mockResolvedValue({ id: 8 }); m.update.mockResolvedValue({ id: 7 }); });
afterEach(() => cleanup());

async function renderPage(currency) {
  m.settings.mockResolvedValue({ default_currency: currency });
  m.list.mockResolvedValue({ items: [{ id: 7, name: "Gold Retainer", sku: "RET-7", unit_price: 500, billing_period: "monthly", status: "active", currency }], total: 1 });
  render(<MemoryRouter><RetainersPage /></MemoryRouter>);
  await screen.findByText("Gold Retainer");
}

describe.each(CASES)("retainer unit price in %s", (currency, step, tooFine, fine, message) => {
  it("create: step and minimum come from the currency", async () => {
    await renderPage(currency);
    fireEvent.click(screen.getByRole("button", { name: /new retainer/i }));
    const dialog = await screen.findByRole("dialog", { name: "Create Retainer" });
    await waitFor(() => expect(numberInput(dialog)).toHaveAttribute("step", step));
    expect(numberInput(dialog)).toHaveAttribute("min", "0");
  });

  it("create: too many decimals is refused with no API call, a valid amount is sent", async () => {
    await renderPage(currency);
    fireEvent.click(screen.getByRole("button", { name: /new retainer/i }));
    const dialog = await screen.findByRole("dialog", { name: "Create Retainer" });
    await waitFor(() => expect(numberInput(dialog)).toHaveAttribute("step", step));
    fireEvent.change(within(dialog).getByPlaceholderText(/monthly consulting retainer/i), { target: { value: "Silver" } });
    fireEvent.change(numberInput(dialog), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /create/i }));
    expect(await within(dialog).findByText(message)).toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(numberInput(dialog), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /create/i }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ default_price: Number(fine), currency });
  });

  it("edit: same step, refusal and valid save", async () => {
    await renderPage(currency);
    fireEvent.click(screen.getByRole("button", { name: "Edit retainer" }));
    const dialog = await screen.findByRole("dialog", { name: /Edit Gold Retainer/ });
    expect(numberInput(dialog)).toHaveAttribute("step", step);
    fireEvent.change(numberInput(dialog), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    expect(await within(dialog).findByText(message)).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(numberInput(dialog), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][1]).toMatchObject({ default_price: Number(fine) });
  });
});
