import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R3-3: product form: default, original (list) and cost price are money in the product's currency.

const m = vi.hoisted(() => ({ list: vi.fn(), listCategories: vi.fn(), create: vi.fn(), update: vi.fn(), nextCode: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  productApi: {
    list: (...a) => m.list(...a), listCategories: (...a) => m.listCategories(...a),
    create: (...a) => m.create(...a), update: (...a) => m.update(...a), nextCode: (...a) => m.nextCode(...a),
  },
}));
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

import ProductListPage from "./product-list";

const PRODUCT = { id: 3, name: "Widget", code: "W-1", default_price: 10, currency: "USD", status: "active", product_type: "service", billing_frequency: "one_time" };
const fieldIn = (dialog, label) => within(dialog).getByText(label).parentElement.querySelector("input, textarea, select");

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [PRODUCT], total: 1 });
  m.listCategories.mockResolvedValue([]);
  m.create.mockResolvedValue({ id: 4 });
  m.update.mockResolvedValue({ id: 3 });
  m.nextCode.mockResolvedValue({ next_code: "PROD-00007", require_sku: false });
});
afterEach(() => cleanup());

async function openEdit(currency) {
  m.list.mockResolvedValue({ items: [{ ...PRODUCT, currency }], total: 1 });
  render(<MemoryRouter><ProductListPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Edit Widget" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: /show advanced fields/i }));
  return dialog;
}

describe.each([["KWD", "0.001", "1.2345", "1.250"], ["JPY", "1", "10.5", "10"], ["GBP", "0.01", "1.005", "1.25"]])("product prices in %s", (currency, step, tooFine, fine) => {
  it(`default, original and cost price use step ${step}`, async () => {
    const dialog = await openEdit(currency);
    for (const label of ["Default Price *", "Original Price", "Cost Price"]) {
      expect(fieldIn(dialog, label)).toHaveAttribute("step", step);
      expect(fieldIn(dialog, label)).toHaveAttribute("min", "0");
    }
  });

  it("refuses a price with too many decimals and saves a valid one", async () => {
    const dialog = await openEdit(currency);
    fireEvent.change(fieldIn(dialog, "Cost Price"), { target: { value: tooFine } });
    const save = within(dialog).getAllByRole("button", { name: /save|update/i }).at(-1);
    fireEvent.click(save);
    expect(await within(dialog).findByText(new RegExp(`Cost price .* for ${currency}`))).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(fieldIn(dialog, "Cost Price"), { target: { value: fine } });
    fireEvent.change(fieldIn(dialog, "Default Price *"), { target: { value: fine } });
    fireEvent.click(save);
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][1]).toMatchObject({ currency });
  });
});
