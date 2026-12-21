import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Part 2: the credit limit in the customer create and edit dialogs follows the customer's currency.

const h = vi.hoisted(() => ({ config: {}, create: vi.fn(), update: vi.fn(), list: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  customerApi: {
    list: (...a) => h.list(...a), getKPI: () => Promise.resolve(null), create: (...a) => h.create(...a),
    update: (...a) => h.update(...a), activate: vi.fn(), deactivate: vi.fn(), suspend: vi.fn(), bulkDelete: vi.fn(), exportData: vi.fn(),
  },
  settingsApi: { getConfig: () => Promise.resolve(h.config) },
}));

import CustomerListPage from "./customer-list";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";

const CUSTOMER = (currency) => ({ id: 1, display_name: "Acme Corp", company_name: "Acme Corporation Ltd", email: "billing@acme.com",
  status: "active", customer_type: "business", currency, created_at: "2026-01-01T00:00:00Z" });

beforeEach(() => {
  vi.clearAllMocks();
  invalidateGlobalBillingConfig();
  h.config = { base_currency: "USD", require_billing_address: false, require_tax_id: false };
  h.create.mockResolvedValue({ id: 9 });
  h.update.mockResolvedValue({ id: 1 });
});
afterEach(() => cleanup());

const openCreate = async (currency) => {
  h.list.mockResolvedValue({ items: [], total: 0 });
  render(<MemoryRouter><CustomerListPage /></MemoryRouter>);
  await waitFor(() => expect(h.list).toHaveBeenCalled());
  fireEvent.click(await screen.findByRole("button", { name: /new customer/i }));
  const dialog = screen.getByRole("dialog", { name: /^New Customer$/i });
  fireEvent.change(within(dialog).getByText(/company name/i).parentElement.querySelector("input"), { target: { value: "New Co" } });
  fireEvent.change(within(dialog).getByText(/^email/i).parentElement.querySelector("input"), { target: { value: "new@co.com" } });
  fireEvent.change(within(dialog).getByLabelText("Currency"), { target: { value: currency } });
  return dialog;
};
const openEdit = async (currency) => {
  h.list.mockResolvedValue({ items: [CUSTOMER(currency)], total: 1 });
  render(<MemoryRouter><CustomerListPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: /^Edit Acme Corp/ }))[0]);
  const dialog = await screen.findByRole("dialog", { name: /edit/i });
  return dialog;
};

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("customer credit limit in %s (list dialogs)", (currency, step, tooFine, fine) => {
  it(`create: step ${step}, minimum 0; too many decimals refused with no API call; valid amount sent`, async () => {
    const dialog = await openCreate(currency);
    const input = within(dialog).getByLabelText("Credit Limit");
    expect(input).toHaveAttribute("step", step);
    expect(input).toHaveAttribute("min", "0");
    fireEvent.change(input, { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^create/i }));
    expect(await within(dialog).findByText(new RegExp(`Credit limit (must be a whole number|can have at most \\d decimal place).* for ${currency}`))).toBeInTheDocument();
    expect(h.create).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^create/i }));
    await waitFor(() => expect(h.create).toHaveBeenCalledTimes(1));
    expect(Number(h.create.mock.calls[0][0].credit_limit)).toBe(Number(fine));
    expect(h.create.mock.calls[0][0].currency).toBe(currency);
  });

  it(`edit: step ${step}; too many decimals refused with no API call; valid amount sent`, async () => {
    const dialog = await openEdit(currency);
    const input = within(dialog).getByLabelText("Credit Limit");
    expect(input).toHaveAttribute("step", step);
    expect(input).toHaveAttribute("min", "0");
    fireEvent.change(input, { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save changes/i }));
    expect(await within(dialog).findByText(new RegExp(`Credit limit (must be a whole number|can have at most \\d decimal place).* for ${currency}`))).toBeInTheDocument();
    expect(h.update).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(h.update).toHaveBeenCalledTimes(1));
    expect(Number(h.update.mock.calls[0][1].credit_limit)).toBe(Number(fine));
  });
});
