import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// Smoke tests for the customer profile's ConfirmModal (shared Modal), driven
// from the header's Deactivate button.

const m = vi.hoisted(() => ({ get: vi.fn(), deactivate: vi.fn(), update: vi.fn() }));

vi.mock("../../../service/billingService", () => {
  // Every list/detail call the profile tabs make resolves empty.
  const stub = (extra = {}) => new Proxy(extra, {
    get: (t, k) => (k in t ? t[k] : (t[k] = vi.fn(() => Promise.resolve([])))),
  });
  return {
    customerApi: stub({ get: (...a) => m.get(...a), deactivate: (...a) => m.deactivate(...a), update: (...a) => m.update(...a) }),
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

const CUSTOMER = { id: 42, display_name: "Acme Corp", company_name: "Acme Corp", email: "a@acme.test", status: "active", customer_type: "business", currency: "USD" };

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(CUSTOMER);
  m.deactivate.mockResolvedValue({});
});
afterEach(() => cleanup());

const openDeactivate = async () => {
  renderWithRouter(<CustomerProfilePage />, { routePath: "/billing/customers/:id", initialEntries: ["/billing/customers/42"] });
  fireEvent.click(await screen.findByRole("button", { name: /^Deactivate$/ }));
  return screen.findByRole("dialog", { name: "Deactivate Customer" });
};

describe("Customer profile ConfirmModal", () => {
  it("opens titled, focuses Cancel (danger), and Confirm deactivates and closes", async () => {
    const dialog = await openDeactivate();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();

    fireEvent.click(within(dialog).getByRole("button", { name: /Deactivate/ }));
    await waitFor(() => expect(m.deactivate).toHaveBeenCalledWith("42"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Deactivate Customer" })).toBeNull());
  });

  it("Cancel closes without deactivating", async () => {
    const dialog = await openDeactivate();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(m.deactivate).not.toHaveBeenCalled();
  });

  it("Esc closes without deactivating", async () => {
    await openDeactivate();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(m.deactivate).not.toHaveBeenCalled();
  });
});

describe("item 268: the edit page has the address in its own fields", () => {
  it("shows street, town, state and postcode, offers the split, and saves the parts", async () => {
    m.get.mockResolvedValue({ ...CUSTOMER, billing_country: "Australia", billing_address: "1 taylors road, NSW 2000", custom_fields: { channel: "web" } });
    m.update.mockResolvedValue({});
    renderWithRouter(<CustomerProfilePage />, { routePath: "/billing/customers/:id", initialEntries: ["/billing/customers/42"] });
    fireEvent.click((await screen.findAllByRole("button", { name: /^Edit/ }))[0]);
    const street = await screen.findByLabelText(/Billing street address/);
    expect(street).toHaveValue("1 taylors road, NSW 2000");
    expect(screen.getByLabelText(/Billing state/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /Split/i }));
    expect(street).toHaveValue("1 taylors road");
    expect(screen.getByLabelText("Billing town or city")).toHaveValue("");                 // never the street
    expect(screen.getByLabelText("Billing postcode")).toHaveValue("2000");
    fireEvent.change(screen.getByLabelText("Billing town or city"), { target: { value: "Sydney" } });
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]);
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    const sent = m.update.mock.calls[0][1];
    expect(JSON.stringify(sent)).toContain("Sydney");
    expect(sent.custom_fields.channel).toBe("web");                                         // nothing else is lost
  });
});
