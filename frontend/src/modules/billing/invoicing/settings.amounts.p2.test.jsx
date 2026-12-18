import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// Part 2: the late payment flat fee takes its step, minimum and decimals from the organization's currency.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a), getConfig: () => Promise.resolve({}) },
  taxApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  invoiceApi: { numberingPreview: vi.fn().mockResolvedValue({ next_number: "INV-1" }) },
  invalidateConfigCache: () => {},
}));

import InvoiceSettingsPage, { validateInvoiceSettings } from "./settings";

beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); });
afterEach(() => cleanup());

const base = { invoice_prefix: "INV-", invoice_number_format: "PREFIX-{YYYY}-{SEQ}", default_due_days: "30", payment_reminder_days_before: "3", invoice_logo_url: "", invoice_watermark: "", late_payment_fee_percentage: "", late_payment_fee_flat: "" };

describe("validateInvoiceSettings(form, currency)", () => {
  it.each([
    ["JPY", "10.5", true], ["JPY", "10", false], ["JPY", "10.0", false],
    ["GBP", "1.005", true], ["GBP", "1.25", false], ["GBP", "1.250", false],
    ["KWD", "1.2345", true], ["KWD", "1.250", false],
  ])("%s flat fee %s -> error %s", (currency, value, bad) => {
    const e = validateInvoiceSettings({ ...base, late_payment_fee_flat: value }, currency);
    expect(Boolean(e.feeFlat)).toBe(bad);
    if (bad) expect(e.feeFlat).toMatch(new RegExp(`Late payment flat fee (must be a whole number|can have at most \\d decimal place).* for ${currency}`));
  });
  it("blank, negative and no-currency cases keep the old behaviour", () => {
    expect(validateInvoiceSettings({ ...base }, "JPY").feeFlat).toBeUndefined();
    expect(validateInvoiceSettings({ ...base, late_payment_fee_flat: "-1" }, "GBP").feeFlat).toMatch(/0 or a positive amount/);
    expect(validateInvoiceSettings({ ...base, late_payment_fee_flat: "1.005" }).feeFlat).toBeUndefined();
  });
});

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("late payment flat fee in %s", (currency, step, tooFine, fine) => {
  const load = async () => {
    m.get.mockResolvedValue({ default_currency: currency, invoice_prefix: "INV-", invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
      invoice_sequence_reset: "annually", default_payment_terms: "net_30", default_due_days: 30 });
    render(<InvoiceSettingsPage />);
    const input = await screen.findByLabelText("Late Payment Flat Fee");
    await waitFor(() => expect(input).toHaveAttribute("step", step));
    return input;
  };

  it(`has step ${step} and minimum 0`, async () => {
    expect(await load()).toHaveAttribute("min", "0");
  });

  it("refuses too many decimals (Save disabled, no API call) and saves a valid amount", async () => {
    const input = await load();
    fireEvent.change(input, { target: { value: tooFine } });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(await screen.findByText(new RegExp(`Late payment flat fee (must be a whole number|can have at most \\d decimal place).* for ${currency}`))).toBeInTheDocument();
    const save = screen.getByRole("button", { name: /save/i });
    expect(save).toBeDisabled();
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(Number(m.update.mock.calls[0][0].late_payment_fee_flat)).toBe(Number(fine));
  });
});
