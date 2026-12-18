import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Part 2: the default credit limit follows the organization's currency (step, minimum, decimals).

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a), getConfig: () => Promise.resolve({}) },
  invalidateConfigCache: () => {},
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import CustomerSettingsPage from "./settings";

beforeEach(() => {
  vi.clearAllMocks();
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());

const open = async (currency) => {
  m.get.mockResolvedValue({ default_payment_terms: "net_30", default_customer_type: "business", customer_numbering_prefix: "C-",
    customer_numbering_format: "PREFIX-{SEQ}", base_currency: currency });
  render(<MemoryRouter><CustomerSettingsPage /></MemoryRouter>);
  return screen.findByLabelText("Default credit limit");
};

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("default credit limit in %s", (currency, step, tooFine, fine) => {
  it(`has step ${step} and minimum 0`, async () => {
    const input = await open(currency);
    await waitFor(() => expect(input).toHaveAttribute("step", step));
    expect(input).toHaveAttribute("min", "0");
  });

  it("refuses more decimals than the currency has (no save) and saves a valid amount", async () => {
    const input = await open(currency);
    await waitFor(() => expect(input).toHaveAttribute("step", step));
    fireEvent.change(input, { target: { value: tooFine } });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent(new RegExp(`Credit limit (must be a whole number|can have at most \\d decimal place).* for ${currency}`));
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(Number(m.update.mock.calls[0][0].credit_limit)).toBe(Number(fine));
  });
});
