import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// BUG-42: the Contacts tab's Phone took letters. Mock setup copied from
// customer-profile.emoji.bug14.test.jsx.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), addContact: vi.fn() }));

vi.mock("../../../service/billingService", () => {
  // Every list/detail call the profile tabs make resolves empty.
  const stub = (extra = {}) => new Proxy(extra, {
    get: (t, k) => (k in t ? t[k] : (t[k] = vi.fn(() => Promise.resolve([])))),
  });
  return {
    customerApi: stub({ get: (...a) => m.get(...a), update: (...a) => m.update(...a), addContact: (...a) => m.addContact(...a) }),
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

const CUSTOMER = { id: 42, display_name: "Acme Display", company_name: "Acme Corp", email: "a@acme.test", status: "active", customer_type: "business", currency: "USD" };

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(CUSTOMER);
  m.addContact.mockResolvedValue({});
});
afterEach(() => cleanup());

const openForm = async () => {
  renderWithRouter(<CustomerProfilePage />, { routePath: "/billing/customers/:id", initialEntries: ["/billing/customers/42"] });
  fireEvent.click((await screen.findAllByRole("button", { name: /Add Contact/ }))[0]);
  const phone = await screen.findByLabelText("Phone");
  const set = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } });
  set("contact-first_name", "Shreyas");
  set("contact-last_name", "A");
  set("contact-email", "shreyas@acme.test");
  return phone;
};

describe("BUG-42 contact phone", () => {
  it("letters never appear in the field", async () => {
    const phone = await openForm();
    fireEvent.change(phone, { target: { value: "sssssssss" } });
    expect(phone).toHaveValue("");
    fireEvent.change(phone, { target: { value: "+91 98765abc 43210" } });
    expect(phone).toHaveValue("+91 98765 43210");
  });

  it("a wrong number is explained and not saved; a right one is saved", async () => {
    const phone = await openForm();
    fireEvent.change(phone, { target: { value: "+91 98765" } });
    expect(screen.getByText(/India \(\+91\) phone numbers must have 10 digits/)).toBeInTheDocument();
    fireEvent.submit(phone.closest("form"));
    expect(m.addContact).not.toHaveBeenCalled();
    fireEvent.change(phone, { target: { value: "+91 98765 43210" } });
    fireEvent.submit(phone.closest("form"));
    await waitFor(() => expect(m.addContact).toHaveBeenCalledWith("42", expect.objectContaining({ phone: "+91 98765 43210" })));
  });
});
