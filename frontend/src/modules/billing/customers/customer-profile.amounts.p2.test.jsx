import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// Part 2: the customer's credit limit follows the customer's currency (step, minimum, decimals on save).

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => {
  const stub = (extra = {}) => new Proxy(extra, {
    get: (t, k) => (k in t ? t[k] : (t[k] = vi.fn(() => Promise.resolve([])))),
  });
  return {
    customerApi: stub({ get: (...a) => m.get(...a), update: (...a) => m.update(...a) }),
    invoiceApi: stub(), paymentApi: stub(), contractApi: stub(),
    subscriptionApi: stub(), creditNoteApi: stub(), quoteApi: stub(),
    settingsApi: stub({ getConfig: vi.fn(() => Promise.resolve({})) }),
  };
});
vi.mock("../../../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: vi.fn(() => Promise.resolve({})),
  subscribeBillingConfigInvalidation: vi.fn(() => () => {}),
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "USD" }) }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import CustomerProfilePage from "./customer-profile";

const customer = (currency) => ({ id: 42, display_name: "Acme Display", company_name: "Acme Corp", email: "a@acme.test", status: "active",
  customer_type: "business", currency });

beforeEach(() => { vi.clearAllMocks(); m.update.mockResolvedValue({}); });
afterEach(() => cleanup());

const edit = async (currency) => {
  m.get.mockResolvedValue(customer(currency));
  renderWithRouter(<CustomerProfilePage />, { routePath: "/billing/customers/:id", initialEntries: ["/billing/customers/42"] });
  fireEvent.click(await screen.findByRole("button", { name: /^Edit$/ }));
  await screen.findByDisplayValue("Acme Display");
  const label = screen.getAllByText("Credit Limit").find((el) => el.tagName === "LABEL");
  return label.parentElement.querySelector("input");
};
const save = () => fireEvent.click(screen.getByRole("button", { name: /Save Changes/ }));

describe.each([
  ["KWD", "0.001", "1.2345", "1.250"],
  ["JPY", "1", "10.5", "10"],
  ["GBP", "0.01", "1.005", "1.25"],
])("customer credit limit in %s", (currency, step, tooFine, fine) => {
  it(`has step ${step} and minimum 0`, async () => {
    const input = await edit(currency);
    expect(input).toHaveAttribute("step", step);
    expect(input).toHaveAttribute("min", "0");
  });

  it("refuses too many decimals on save (no API call) and sends a valid amount", async () => {
    const input = await edit(currency);
    fireEvent.change(input, { target: { value: tooFine } });
    save();
    expect(await screen.findByText(new RegExp(`Credit limit (must be a whole number|can have at most \\d decimal place).* for ${currency}`))).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: fine } });
    save();
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][1].credit_limit).toBe(Number(fine));
  });
});
