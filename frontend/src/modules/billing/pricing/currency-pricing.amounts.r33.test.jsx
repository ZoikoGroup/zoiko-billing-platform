import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: currency pricing: the price is a rate (4 decimals); the cost price follows the row's currency.

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), products: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  currencyPricingApi: { list: (...a) => m.list(...a), create: (...a) => m.create(...a), update: vi.fn(), deactivate: vi.fn() },
  productApi: { list: (...a) => m.products(...a) },
}));
vi.mock("../../../service/billingConfigCache", async (importOriginal) => ({
  ...(await importOriginal()),
  loadGlobalBillingConfig: () => Promise.resolve({ default_currency: "INR" }),
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import CurrencyPricingPage from "./currency-pricing";

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [], total: 0, page: 1, per_page: 20, pages: 1 });
  m.products.mockResolvedValue({ items: [{ id: 3, name: "Widget" }] });
  m.create.mockResolvedValue({ id: 8 });
});
afterEach(() => cleanup());

async function open(currency) {
  render(<MemoryRouter><CurrencyPricingPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: /add currency price/i }))[0]);
  const dialog = await screen.findByRole("dialog", { name: "Add Currency Pricing" });
  const [product, cur] = within(dialog).getAllByRole("combobox");
  fireEvent.change(product, { target: { value: "3" } });
  fireEvent.change(cur, { target: { value: currency } });
  return dialog;
}

describe.each([["KWD", "0.001", "2.5555", "2.555"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("currency pricing in %s", (currency, step, tooFine, fine) => {
  it(`cost price uses step ${step}; price keeps the 4-decimal rate step`, async () => {
    const dialog = await open(currency);
    expect(within(dialog).getByLabelText("Cost Price")).toHaveAttribute("step", step);
    expect(within(dialog).getByLabelText("Price *")).toHaveAttribute("step", "0.0001");
  });

  it("refuses a cost price with too many decimals", async () => {
    const dialog = await open(currency);
    fireEvent.change(within(dialog).getByLabelText("Price *"), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText("Cost Price"), { target: { value: tooFine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(new RegExp(`Cost price .* for ${currency}`));
    expect(m.create).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText("Cost Price"), { target: { value: fine } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ currency, cost_price: Number(fine) });
  });
});

it("a price with more than 4 decimals is refused", async () => {
  const dialog = await open("KWD");
  fireEvent.change(within(dialog).getByLabelText("Price *"), { target: { value: "1.23456" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(/Price can have at most 4 decimal places/);
  expect(m.create).not.toHaveBeenCalled();
});
