import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// Part 2 (next release): the Record Payment wizard's money amounts (payment amount, allocation amount, gateway fee)
// take their step and minimum from the payment's currency, and are refused with more decimals than it has.

if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

const m = vi.hoisted(() => ({
  paymentList: vi.fn(), create: vi.fn(), allocate: vi.fn(), listMethods: vi.fn(),
  invoiceList: vi.fn(), invoiceGet: vi.fn(), customerSearch: vi.fn(), customerGet: vi.fn(),
}));

vi.mock("../../../service/billingService", () => ({
  paymentApi: {
    list: (...a) => m.paymentList(...a), create: (...a) => m.create(...a), allocate: (...a) => m.allocate(...a),
    listMethods: (...a) => m.listMethods(...a), updateStatus: vi.fn(),
    getDashboardStats: () => Promise.resolve({}),
  },
  invoiceApi: { list: (...a) => m.invoiceList(...a), get: (...a) => m.invoiceGet(...a) },
  customerApi: { search: (...a) => m.customerSearch(...a), get: (...a) => m.customerGet(...a) },
  creditNoteApi: { list: () => Promise.resolve({ items: [] }) },
  settingsApi: { getConfig: () => Promise.resolve({ base_currency: "USD" }) },
}));

import PaymentListPage from "./payment-list";

const customer = (currency) => ({ id: 42, display_name: "Acme Corp", email: "acme@example.com", currency });
const invoice = (currency) => ({ id: 88, customer_id: 42, invoice_number: "INV-88", total_amount: 1000, paid_amount: 0, status: "sent", currency });

beforeEach(() => {
  vi.clearAllMocks();
  m.paymentList.mockResolvedValue({ items: [], total: 0 });
  m.create.mockResolvedValue({ id: 999 });
  m.allocate.mockResolvedValue({ amount: 1 });
  m.listMethods.mockResolvedValue([]);
  m.invoiceList.mockResolvedValue({ items: [] });
});
afterEach(() => cleanup());

const open = async (currency, { withInvoice = false } = {}) => {
  m.customerGet.mockResolvedValue(customer(currency));
  m.customerSearch.mockResolvedValue([customer(currency)]);
  m.invoiceGet.mockResolvedValue(invoice(currency));
  const qs = `create=1&customer_id=42${withInvoice ? "&invoice_id=88" : ""}`;
  render(
    <MemoryRouter initialEntries={[`/billing/payments?${qs}`]}>
      <Routes><Route path="/billing/payments" element={<PaymentListPage />} /></Routes>
    </MemoryRouter>,
  );
  const dialog = await screen.findByRole("dialog", { name: "Record Payment" }, { timeout: 4000 });
  await waitFor(() => expect(within(dialog).getByLabelText(/^Amount(?: \([A-Z]{3}\))? \*$/)).toHaveAttribute("step"));
  await waitFor(() => expect(within(dialog).getAllByText(/Acme Corp/).length).toBeGreaterThan(0));
  return dialog;
};
const amountBox = (d) => within(d).getByLabelText(/^Amount(?: \([A-Z]{3}\))? \*$/);
const boxAfter = (d, label) => within(d).getByText(label).parentElement.querySelector("input");
const type = (el, v) => fireEvent.change(el, { target: { value: v } });
const next = (d) => fireEvent.click(within(d).getByRole("button", { name: /^continue$/i }));
const alertText = (d) => within(d).findByText(/(must be a whole number|can have at most \d decimal place)/);

describe.each([
  ["JPY", "1", "10.5", "10", "whole number"],
  ["GBP", "0.01", "1.005", "1.25", "at most 2 decimal places"],
  ["KWD", "0.001", "1.2345", "1.250", "at most 3 decimal places"],
])("payment amounts in %s", (currency, step, tooFine, fine, wording) => {
  it(`uses step ${step} and minimum 0 for the amount`, async () => {
    const d = await open(currency);
    expect(amountBox(d)).toHaveAttribute("step", step);
    expect(amountBox(d)).toHaveAttribute("min", "0");
  });

  it("refuses a payment amount with too many decimals on Continue, and lets a valid one through", async () => {
    const d = await open(currency);
    type(amountBox(d), tooFine);
    next(d);
    const err = await alertText(d);
    expect(err).toHaveTextContent(new RegExp(`Payment amount .*${wording}.* for ${currency}`));
    expect(screen.queryByText(/Allocate|Review/i, { selector: "h3" })).toBeNull();
    expect(m.create).not.toHaveBeenCalled();
    type(amountBox(d), fine);
    next(d);
    await waitFor(() => expect(within(d).queryByText(/(must be a whole number|can have at most)/)).toBeNull());
    expect(within(d).queryByLabelText(/^Amount(?: \([A-Z]{3}\))? \*$/)).toBeNull();      // moved past step 1
  });

  it("uses the currency step on the allocation amount and refuses too many decimals", async () => {
    const d = await open(currency, { withInvoice: true });
    type(amountBox(d), fine);
    next(d);
    const alloc = await waitFor(() => boxAfter(d, "Allocation Amount") || (() => { throw new Error("no allocation"); })());
    expect(alloc).toHaveAttribute("step", step);
    expect(alloc).toHaveAttribute("min", "0");
    type(alloc, tooFine);
    next(d);
    expect(await alertText(d)).toHaveTextContent(new RegExp(`(Payment|Allocation) amount .*${wording}.* for ${currency}`));
    expect(m.create).not.toHaveBeenCalled();
  });

  it("uses the currency step on the gateway fee, refuses too many decimals, and sends a valid payment", async () => {
    const d = await open(currency);
    type(amountBox(d), fine);
    next(d);
    await waitFor(() => expect(within(d).queryByLabelText(/^Amount(?: \([A-Z]{3}\))? \*$/)).toBeNull());
    next(d);                                                           // step 2 -> 3
    const fee = await waitFor(() => boxAfter(d, "Gateway Fee") || (() => { throw new Error("no fee"); })());
    expect(fee).toHaveAttribute("step", step);
    expect(fee).toHaveAttribute("min", "0");
    type(fee, tooFine);
    next(d);                                                           // step 3 -> 4 is refused
    expect(await within(d).findByText(new RegExp(`Gateway fee .*${wording}.* for ${currency}`))).toBeInTheDocument();
    expect(within(d).queryByRole("button", { name: "Record Payment" })).toBeNull();
    expect(m.create).not.toHaveBeenCalled();
    type(boxAfter(d, "Gateway Fee"), fine);
    next(d);
    fireEvent.click(await within(d).findByRole("button", { name: "Record Payment" }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0]).toMatchObject({ currency, amount: Number(fine), gateway_fee: Number(fine) });
  });
});
