process.env.TZ = "Asia/Kolkata";

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: the discount form's money amounts take their step, minimum and validation from the discount's currency.

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  discountApi: { list: (...a) => m.list(...a), create: (...a) => m.create(...a), update: vi.fn(), deactivate: vi.fn() },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "INR", default_currency: "INR" }), get: () => Promise.resolve({ default_currency: "INR" }) },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children, actions }) => <div><h1>{title}</h1>{actions}{children}</div> }));

import DiscountEnginePage from "./discount-engine";

beforeEach(() => { vi.clearAllMocks(); m.list.mockResolvedValue({ items: [], total: 0, page: 1, per_page: 20, pages: 1 }); m.create.mockResolvedValue({ id: 10 }); });
afterEach(() => cleanup());

const openCreate = async (currency) => {
  render(<MemoryRouter><DiscountEnginePage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: /create discount/i }))[0]);
  const dialog = screen.getByRole("dialog", { name: "Create Discount" });
  fireEvent.change(within(dialog).getByLabelText("Currency"), { target: { value: currency } });
  fireEvent.change(within(dialog).getByLabelText("Value Type"), { target: { value: "fixed" } });
  fireEvent.change(within(dialog).getByLabelText("Name *"), { target: { value: "Spring" } });
  return dialog;
};
const submit = (dialog) => fireEvent.click(within(dialog).getAllByRole("button", { name: /create discount/i }).at(-1));

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("discount amounts in %s", (currency, step, tooFine, fine) => {
  it(`uses step ${step} for the fixed value, minimum order and maximum discount`, async () => {
    const dialog = await openCreate(currency);
    for (const label of ["Value *", "Min Order Amount", "Max Discount"]) {
      const input = within(dialog).getByLabelText(label);
      expect(input).toHaveAttribute("step", step);
      expect(input).toHaveAttribute("min", "0");
    }
  });

  it("refuses more decimals than the currency has, and sends a valid amount", async () => {
    const dialog = await openCreate(currency);
    fireEvent.change(within(dialog).getByLabelText("Value *"), { target: { value: tooFine } });
    submit(dialog);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(new RegExp(`Discount value (must be a whole number|can have at most \\d decimal place).* for ${currency}`));
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Value *"), { target: { value: fine } });
    fireEvent.change(within(dialog).getByLabelText("Max Discount"), { target: { value: tooFine } });
    submit(dialog);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/Max discount/);
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Max Discount"), { target: { value: fine } });
    submit(dialog);
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ currency, value_type: "fixed", discount_value: Number(fine), max_discount_amount: Number(fine) });
  });
});

describe("a percentage is not money", () => {
  it("keeps step 0.01 whatever the currency", async () => {
    const dialog = await openCreate("JPY");
    fireEvent.change(within(dialog).getByLabelText("Value Type"), { target: { value: "percentage" } });
    expect(within(dialog).getByLabelText("Value *")).toHaveAttribute("step", "0.01");
    fireEvent.change(within(dialog).getByLabelText("Value *"), { target: { value: "12.5" } });
    submit(dialog);
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
  });
});
