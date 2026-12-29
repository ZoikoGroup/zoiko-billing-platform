import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// BUG-14: the customer profile's name fields (display, company, legal, contact
// person) reject emoji inline and keep Save Changes disabled. Mock setup copied
// from customer-profile.editbar.b5.test.jsx.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));

vi.mock("../../../service/billingService", () => {
  // Every list/detail call the profile tabs make resolves empty.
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

const CUSTOMER = { id: 42, display_name: "Acme Display", company_name: "Acme Corp", email: "a@acme.test", status: "active", customer_type: "business", currency: "USD" };

let link;
beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(CUSTOMER);
  m.update.mockResolvedValue({});
  link = document.createElement("a");
  link.href = "/billing/customers";
  link.textContent = "All customers";
  link.addEventListener("click", (e) => e.preventDefault());
  document.body.appendChild(link);
});
afterEach(() => {
  link.remove();
  vi.restoreAllMocks();
  cleanup();
});

const startEditing = async () => {
  renderWithRouter(<CustomerProfilePage />, { routePath: "/billing/customers/:id", initialEntries: ["/billing/customers/42"] });
  fireEvent.click(await screen.findByRole("button", { name: /^Edit$/ }));
  await screen.findByDisplayValue("Acme Display");
};

const EMOJI = String.fromCodePoint(0x1f60a, 0x1f602);

describe("Customer profile - emoji in name fields (BUG-14)", () => {
  it("shows an inline error on Company Name and blocks Save Changes", async () => {
    await startEditing();
    const company = screen.getByRole("textbox", { name: "Company Name" });
    const save = screen.getByRole("button", { name: /Save Changes/ });

    fireEvent.change(company, { target: { value: `Aster Technologies Private Limited${EMOJI}` } });
    expect(screen.getByText("Company name can't contain emojis")).toBeInTheDocument();
    expect(company).toHaveAttribute("aria-invalid", "true");
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(m.update).not.toHaveBeenCalled();

    fireEvent.change(company, { target: { value: "Aster Technologies Private Limited" } });
    expect(screen.queryByText("Company name can't contain emojis")).toBeNull();
    expect(save).toBeEnabled();
  });

  it("applies the same rule to Display Name and the contact person's names", async () => {
    await startEditing();
    const save = screen.getByRole("button", { name: /Save Changes/ });
    fireEvent.change(screen.getByRole("textbox", { name: "Display Name" }), { target: { value: `Acme${EMOJI}` } });
    fireEvent.change(screen.getByRole("textbox", { name: "First Name" }), { target: { value: `Riya${EMOJI}` } });
    expect(screen.getByText("Display name can't contain emojis")).toBeInTheDocument();
    expect(screen.getByText("First name can't contain emojis")).toBeInTheDocument();
    expect(save).toBeDisabled();
  });

  it("saves non-English names and business punctuation", async () => {
    await startEditing();
    const hindi = String.fromCodePoint(0x091f, 0x093e, 0x091f, 0x093e);
    fireEvent.change(screen.getByRole("textbox", { name: "Company Name" }), { target: { value: "AT&T (India) Pvt. Ltd., R&D / Ops - O'Brien" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Display Name" }), { target: { value: hindi } });
    expect(screen.queryByText(/can't contain emojis/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/ }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith("42", expect.objectContaining({ display_name: hindi })));
  });
});
