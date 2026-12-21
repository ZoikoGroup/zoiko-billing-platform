import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, act, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Covers two Create Invoice defects:
//  A. A selected product showed 0.00 -- the picker read original_price (the
//     optional list price, "0.00" for most products and truthy as a string)
//     ahead of default_price, and line pricing picked an arbitrary plan.
//  B. The customer field showed nothing until a name was typed.

const mockInvoiceCreate = vi.fn();
const mockInvoiceBulkSetItems = vi.fn();
const mockInvoiceGet = vi.fn();
const mockInvoiceSendEmail = vi.fn();
const mockCustomerSearch = vi.fn();
const mockCustomerList = vi.fn();
const mockCustomerGet = vi.fn();
const mockProductList = vi.fn();
const mockProductGet = vi.fn();
const mockProductListCategories = vi.fn();
const mockSettingsGetConfig = vi.fn();
const mockSettingsGetExchangeRatePair = vi.fn();
const mockTaxList = vi.fn();
const mockPricingListByProduct = vi.fn();
const mockPricingResolvePrice = vi.fn();
const mockPricingApplicablePlans = vi.fn();

vi.mock("../../../service/billingService", () => ({
  invoiceApi: {
    create: (...args) => mockInvoiceCreate(...args),
    bulkSetItems: (...args) => mockInvoiceBulkSetItems(...args),
    get: (...args) => mockInvoiceGet(...args),
    sendEmail: (...args) => mockInvoiceSendEmail(...args),
  },
  customerApi: {
    search: (...args) => mockCustomerSearch(...args),
    list: (...args) => mockCustomerList(...args),
    get: (...args) => mockCustomerGet(...args),
  },
  productApi: {
    list: (...args) => mockProductList(...args),
    get: (...args) => mockProductGet(...args),
    listCategories: (...args) => mockProductListCategories(...args),
  },
  settingsApi: {
    getConfig: (...args) => mockSettingsGetConfig(...args),
    getExchangeRatePair: (...args) => mockSettingsGetExchangeRatePair(...args),
  },
  taxApi: {
    list: (...args) => mockTaxList(...args),
  },
  pricingApi: {
    listByProduct: (...args) => mockPricingListByProduct(...args),
    resolvePrice: (...args) => mockPricingResolvePrice(...args),
    applicablePlans: (...args) => mockPricingApplicablePlans(...args),
  },
}));

import CreateInvoiceWizard from "./create-invoice-wizard";

const ORG_SETTINGS = {
  base_currency: "USD",
  default_currency: "USD",
  default_due_days: 30,
  default_payment_terms: "net_30",
  auto_generate_invoice_number: true,
  relationship_terminology: "customer",
};

const ACME = { id: 1, display_name: "Acme Corp", company_name: "Acme Corp", email: "acme@example.com", phone: "+1 555 0100" };
const GLOBEX = { id: 2, display_name: "Globex", company_name: "Globex", email: "billing@globex.test", phone: "+1 555 0200" };
const FULL_CUSTOMERS = {
  1: { ...ACME, currency: "USD", payment_terms: "net_30", billing_address: "123 Main St", status: "active" },
  2: { ...GLOBEX, currency: "USD", payment_terms: "net_30", billing_address: "9 Elm Rd", status: "active" },
};

// Shapes match ProductResponse: money arrives as strings, and original_price
// is "0.00" on most real products.
const AUDIT = { id: 60, name: "Website Audit", code: "AUD", description: "Full website audit", currency: "USD", default_price: "1500.00", original_price: "0.00", tax_percentage: "0.00", default_discount: "0.00", product_type: "service" };
const HOSTING = { id: 61, name: "Hosting", code: "HST", description: "Managed hosting", currency: "USD", default_price: "250.00", original_price: "0.00", tax_percentage: "0.00", default_discount: "0.00", product_type: "service" };
const UNPRICED = { id: 62, name: "Custom Work", code: "CUS", description: "Custom work", currency: "USD", default_price: "0.00", original_price: "0.00", tax_percentage: "0.00", default_discount: "0.00", product_type: "service" };

const catalogResolution = (product) => ({
  product_id: product.id, product_name: product.name,
  base_price: product.default_price, resolved_price: product.default_price,
  pricing_plan_id: null, price_source: "catalog", currency: product.currency,
});

function renderWizard() {
  render(
    <MemoryRouter>
      <CreateInvoiceWizard onClose={vi.fn()} onCreated={vi.fn()} />
    </MemoryRouter>
  );
}

const customerInput = () => screen.findByLabelText(/search customer/i);
const clickNext = () => fireEvent.click(screen.getByRole("button", { name: "Next" }));
const clickBack = () => fireEvent.click(screen.getByRole("button", { name: "Back" }));

async function selectCustomerFromList(name = /Acme Corp/i) {
  fireEvent.focus(await customerInput());
  fireEvent.click(await screen.findByRole("option", { name }));
  await screen.findByText("Billing Address");
}

async function goToLineItems() {
  await selectCustomerFromList();
  clickNext();
  await screen.findByLabelText(/invoice date/i);
  clickNext();
  await screen.findByPlaceholderText(/search products to add/i);
}

async function addProducts(term, names) {
  const input = screen.getByPlaceholderText(/search products to add/i);
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: term } });
  for (const name of names) {
    fireEvent.click(await screen.findByRole("option", { name: new RegExp(name, "i") }, { timeout: 2000 }));
  }
  fireEvent.click(screen.getByRole("button", { name: /add selected/i }));
}

// ProductSelector refetches categories on re-render; flush the trailing
// fetch inside act() before leaving step 3.
async function settle() {
  await act(async () => { await new Promise((r) => setTimeout(r, 300)); });
}

const runningTotals = () => screen.getByLabelText(/invoice running totals/i);

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();

  mockSettingsGetConfig.mockResolvedValue(ORG_SETTINGS);
  mockSettingsGetExchangeRatePair.mockResolvedValue({ rate: 1, source: "cached" });
  mockTaxList.mockResolvedValue([]);
  mockCustomerList.mockResolvedValue({ items: [ACME, GLOBEX], total: 2 });
  mockCustomerSearch.mockResolvedValue([ACME]);
  mockCustomerGet.mockImplementation((id) => Promise.resolve(FULL_CUSTOMERS[id]));
  mockProductList.mockResolvedValue({ items: [AUDIT, HOSTING, UNPRICED], total: 3 });
  mockProductListCategories.mockResolvedValue([]);
  mockPricingListByProduct.mockResolvedValue([]);
  mockPricingApplicablePlans.mockResolvedValue([]);
  mockPricingResolvePrice.mockImplementation(({ product_id }) => {
    const product = [AUDIT, HOSTING, UNPRICED].find((p) => p.id === product_id);
    return Promise.resolve(catalogResolution(product));
  });
  mockInvoiceCreate.mockResolvedValue({ id: 501, invoice_number: "INV-000501" });
  mockInvoiceBulkSetItems.mockResolvedValue({});
  mockInvoiceGet.mockResolvedValue({ id: 501, invoice_number: "INV-000501", status: "draft" });
  mockInvoiceSendEmail.mockResolvedValue({ email_delivered: true });
});

const rows = () => screen.queryAllByLabelText(/^unit price for item \d+/i);
const qty = (n) => Number(screen.getByLabelText(new RegExp(`quantity for item ${n}`, "i")).value);

async function addViaBulkPicker(term, name, quantity) {
  fireEvent.click(screen.getByRole("button", { name: /add products \/ services/i }));
  const dialog = await screen.findByRole("dialog");
  const search = dialog.querySelector('input[type="search"]') || within(dialog).getAllByRole("textbox")[0];
  fireEvent.change(search, { target: { value: term } });
  fireEvent.click(await within(dialog).findByRole("option", { name: new RegExp(name, "i") }, { timeout: 2000 }));
  if (quantity) {
    const q = within(dialog).queryByLabelText(/quantity/i);
    if (q) fireEvent.change(q, { target: { value: String(quantity) } });
  }
  fireEvent.click(within(dialog).getByRole("button", { name: /add (selected|\d+|items)/i }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
}

describe("duplicate catalogue products — the real add paths", () => {
  it("dropdown multi-select: the same product added twice is one row, quantity 2, amount doubled", async () => {
    renderWizard();
    await goToLineItems();
    await addProducts("Web", ["Website Audit"]);
    await screen.findByLabelText(/unit price for item 1/i);
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(qty(1)).toBe(2));
    expect(rows()).toHaveLength(1);
    expect(screen.getByText(/Amount: .*3,000\.00/)).toBeInTheDocument();
    await settle();
  });

  it("third add makes quantity 3; the merged quantity can be edited and the row removed", async () => {
    renderWizard();
    await goToLineItems();
    for (let i = 0; i < 3; i += 1) {
      await addProducts("Web", ["Website Audit"]);
      await waitFor(() => expect(qty(1)).toBe(i + 1));
    }
    expect(rows()).toHaveLength(1);
    fireEvent.change(screen.getByLabelText(/quantity for item 1/i), { target: { value: "5" } });
    expect(screen.getByText(/Amount: .*7,500\.00/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /remove item 1/i }));
    expect(rows()).toHaveLength(0);
    await settle();
  });

  it("different products stay separate rows", async () => {
    renderWizard();
    await goToLineItems();
    await addProducts("a", ["Website Audit", "Hosting"]);
    await screen.findByLabelText(/unit price for item 2/i);
    expect(rows()).toHaveLength(2);
    await settle();
  });

  it.each([
    ["price", /unit price for item 1/i, "1400"],
    ["tax rate", /tax for item 1/i, "18"],
    ["discount", /discount for item 1/i, "5"],
    ["description", /description for item 1/i, "Audit, phase 1"],
  ])("BUG-31: the %s was edited on the first row: adding again raises its quantity and keeps the edit", async (_, label, value) => {
    renderWizard();
    await goToLineItems();
    await addProducts("Web", ["Website Audit"]);
    fireEvent.change(await screen.findByLabelText(label), { target: { value } });
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(qty(1)).toBe(2));
    expect(rows()).toHaveLength(1);
    expect(screen.getByText("Website Audit is already on this invoice, so its quantity is now 2.")).toBeInTheDocument();
    await settle();
    expect(screen.getByLabelText(label).value).toBe(value);
  });

  it("BUG-31: volume pricing gives one row, priced for the combined quantity", async () => {
    mockPricingResolvePrice.mockImplementation(({ quantity }) => Promise.resolve({
      ...catalogResolution(AUDIT), price_source: "pricing_plan", pricing_plan_id: 9,
      resolved_price: quantity >= 3 ? "1000.00" : quantity === 2 ? "1200.00" : "1500.00",
    }));
    renderWizard();
    await goToLineItems();
    await addProducts("Web", ["Website Audit"]);
    await screen.findByLabelText(/unit price for item 1/i);
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(Number(screen.getByLabelText(/unit price for item 1/i).value)).toBe(1200));
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(Number(screen.getByLabelText(/unit price for item 1/i).value)).toBe(1000));
    expect(qty(1)).toBe(3);
    expect(rows()).toHaveLength(1);
    expect(screen.getByText(/Amount: .*3,000\.00/)).toBeInTheDocument();
    await settle();
  });

  it("a manual line with the product's name is never merged with the catalogue product", async () => {
    renderWizard();
    await goToLineItems();
    fireEvent.click(screen.getByRole("button", { name: /add line item/i }));
    fireEvent.change(await screen.findByLabelText(/description for item 1/i), { target: { value: "Website Audit" } });
    fireEvent.change(screen.getByLabelText(/unit price for item 1/i), { target: { value: "1500" } });
    await addProducts("Web", ["Website Audit"]);
    await screen.findByLabelText(/unit price for item 2/i);
    expect(rows()).toHaveLength(2);
    await settle();
  });

  it("bulk picker: the same product added twice (and once more from the dropdown) is one row", async () => {
    renderWizard();
    await goToLineItems();
    await addViaBulkPicker("Web", "Website Audit");
    await screen.findByLabelText(/unit price for item 1/i);
    await addViaBulkPicker("Web", "Website Audit");
    await waitFor(() => expect(qty(1)).toBe(2));
    expect(rows()).toHaveLength(1);
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(qty(1)).toBe(3));
    expect(rows()).toHaveLength(1);
    await settle();
  });

  it("the merged row is submitted once with the combined quantity", async () => {
    renderWizard();
    await goToLineItems();
    await addProducts("Web", ["Website Audit"]);
    await screen.findByLabelText(/unit price for item 1/i);
    await addProducts("Web", ["Website Audit"]);
    await waitFor(() => expect(qty(1)).toBe(2));
    await settle();
    clickNext(); await screen.findByLabelText(/global discount/i);
    clickNext();
    await screen.findByText("Line Items (1)");
    expect(screen.getByText(/^2 × .*1,500\.00$/)).toBeInTheDocument();
    clickNext(); clickNext();
    await screen.findByText(/Ready to Save/i);
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() => expect(mockInvoiceBulkSetItems).toHaveBeenCalledTimes(1));
    const [, items] = mockInvoiceBulkSetItems.mock.calls[0];
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ product_id: 60, quantity: 2, unit_price: 1500 });
  });
});
