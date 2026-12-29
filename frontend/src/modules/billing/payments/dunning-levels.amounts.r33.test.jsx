import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: the dunning flat fee is money in the organization's currency (step, minimum and validation); the fee
// percentage is not money.

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), currency: "KWD" }));
vi.mock("../../../service/billingService", () => ({
  dunningApi: { listLevels: (...a) => m.list(...a), createLevel: (...a) => m.create(...a), deleteLevel: vi.fn(), updateLevel: vi.fn() },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: m.currency }) }));

import DunningLevelsPage, { validateDunningLevelForm } from "./dunning-levels";

beforeEach(() => { vi.clearAllMocks(); m.list.mockResolvedValue([]); m.create.mockResolvedValue({ id: 1 }); });
afterEach(() => cleanup());

async function openNew(currency) {
  m.currency = currency;
  render(<MemoryRouter><DunningLevelsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: /New Level/ }));
  const dialog = await screen.findByRole("dialog", { name: "New Dunning Level" });
  fireEvent.change(within(dialog).getByLabelText(/Level Number/), { target: { value: "1" } });
  fireEvent.change(within(dialog).getByLabelText(/^Name/), { target: { value: "Late fee" } });
  fireEvent.change(within(dialog).getByLabelText(/Min Days Overdue/), { target: { value: "5" } });
  return dialog;
}

describe.each([["KWD", "0.001", "2.5555", "2.555"], ["JPY", "1", "150.5", "150"], ["GBP", "0.01", "5.005", "5.25"]])("dunning flat fee in %s", (currency, step, tooFine, fine) => {
  it(`uses step ${step} and minimum 0; the fee percentage stays 0.01`, async () => {
    const dialog = await openNew(currency);
    const fee = within(dialog).getByLabelText("Flat Fee");
    expect(fee).toHaveAttribute("step", step);
    expect(fee).toHaveAttribute("min", "0");
    expect(within(dialog).getByLabelText("Fee Percentage")).toHaveAttribute("step", "0.01");
  });

  it("refuses too many decimals and sends a valid fee", async () => {
    const dialog = await openNew(currency);
    fireEvent.change(within(dialog).getByLabelText("Flat Fee"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText(new RegExp(`Flat fee .* for ${currency}`))).toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Flat Fee"), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ fee_amount: Number(fine) });
  });
});

it("validateDunningLevelForm checks the fee against the given currency", () => {
  const form = { level_number: "1", name: "x", min_days_overdue: "1", max_days_overdue: "", fee_amount: "1.5", fee_percentage: "0" };
  expect(validateDunningLevelForm(form, { currency: "JPY" })).toMatch(/whole number/);
  expect(validateDunningLevelForm(form, { currency: "KWD" })).toBeNull();
});
