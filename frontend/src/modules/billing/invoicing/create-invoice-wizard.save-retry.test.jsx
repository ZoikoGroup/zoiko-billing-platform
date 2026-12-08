import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// This wizard is the money-creating action for the whole billing platform:
// it builds an invoice + line-item payload and POSTs it via invoiceApi.create /
// invoiceApi.bulkSetItems. These tests mock every API the component touches on
// mount (settings/tax/customer search) and on submit, then drive the wizard
// through its real steps exactly as a user would (Next/Back + form fields),
// asserting on the mocked API call counts/args rather than on internals.

const mockInvoiceCreate = vi.fn();
const mockInvoiceBulkSetItems = vi.fn();
const mockInvoiceGet = vi.fn();
const mockInvoiceSendEmail = vi.fn();
const mockInvoiceUpdate = vi.fn();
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

vi.mock("../../../service/billingService", () => ({
  invoiceApi: {
    create: (...args) => mockInvoiceCreate(...args),
    bulkSetItems: (...args) => mockInvoiceBulkSetItems(...args),
    get: (...args) => mockInvoiceGet(...args),
    sendEmail: (...args) => mockInvoiceSendEmail(...args),
    update: (...args) => mockInvoiceUpdate(...args),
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

const CUSTOMER_SEARCH_RESULT = {
  id: 1,
  display_name: "Acme Corp",
  company_name: "Acme Corp",
  email: "acme@example.com",
};

const CUSTOMER_FULL = {
  id: 1,
  display_name: "Acme Corp",
  company_name: "Acme Corp",
  email: "acme@example.com",
  currency: "USD",
  payment_terms: "net_30",
  billing_address: "123 Main St",
  status: "active",
};

function renderWizard(props = {}) {
  const onClose = props.onClose || vi.fn();
  const onCreated = props.onCreated || vi.fn();
  render(
    <MemoryRouter>
      <CreateInvoiceWizard {...props} onClose={onClose} onCreated={onCreated} />
    </MemoryRouter>
  );
  return { onClose, onCreated };
}

async function selectCustomer() {
  const input = await screen.findByLabelText(/search customer/i);
  fireEvent.change(input, { target: { value: "Acme" } });
  const option = await screen.findByRole("option", { name: /Acme Corp/i }, { timeout: 2000 });
  fireEvent.click(option);
  // Confirms handleCustomerSelect's async customerApi.get resolved and the
  // form actually carries the selected customer forward.
  await screen.findByText("Acme Corp");
}

function clickNext() {
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
}

function clickBack() {
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
}

// ProductSelector (always mounted on step 3, in dropdown mode) re-fetches its
// category list (productApi.listCategories) on every render, because the
// wizard passes it a brand-new inline `fetchCategories` callback each time —
// so every field edit on this step (which re-renders the wizard) kicks off
// another categories fetch. Flush the trailing one under act() with a
// real-timer wait, after the *last* step-3 edit, so its setState doesn't fire
// outside act() once the test has moved on to a later step.
async function waitForProductSelectorToSettle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 300));
  });
  expect(mockProductListCategories).toHaveBeenCalled();
}

async function addLineItem({ description, quantity, unitPrice, tax, discount }) {
  fireEvent.click(screen.getByRole("button", { name: /add line item/i }));
  if (description !== undefined) {
    const descInput = await screen.findByLabelText(/description for item 1/i);
    fireEvent.change(descInput, { target: { value: description } });
  }
  if (quantity !== undefined) {
    fireEvent.change(screen.getByLabelText(/quantity for item 1/i), { target: { value: quantity } });
  }
  if (unitPrice !== undefined) {
    fireEvent.change(screen.getByLabelText(/unit price for item 1/i), { target: { value: unitPrice } });
  }
  if (discount !== undefined) {
    fireEvent.change(screen.getByLabelText(/discount for item 1/i), { target: { value: discount } });
  }
  if (tax !== undefined) {
    fireEvent.change(screen.getByLabelText(/tax for item 1/i), { target: { value: tax } });
  }
  await waitForProductSelectorToSettle();
}

// Drives the wizard from a freshly-selected customer (step 1) all the way to
// step 7 ("Actions"), filling in one valid line item along the way.
async function advanceToActionsStep(line = { description: "Consulting Services", quantity: "3", unitPrice: "150" }) {
  clickNext(); // step 1 -> 2 (customer already selected)
  await screen.findByLabelText(/invoice date/i);
  clickNext(); // step 2 -> 3
  await addLineItem(line);
  clickNext(); // step 3 -> 4
  await screen.findByLabelText(/global discount/i);
  clickNext(); // step 4 -> 5
  await screen.findByText(/Line Items \(1\)/i);
  clickNext(); // step 5 -> 6 (PDF preview)
  clickNext(); // step 6 -> 7
  await screen.findByText(/Ready to Save/i);
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();

  mockSettingsGetConfig.mockResolvedValue(ORG_SETTINGS);
  mockSettingsGetExchangeRatePair.mockResolvedValue({ rate: 1, source: "cached" });
  mockTaxList.mockResolvedValue([]);
  mockCustomerSearch.mockResolvedValue([CUSTOMER_SEARCH_RESULT]);
  mockCustomerList.mockResolvedValue({ items: [], total: 0 });
  mockCustomerGet.mockResolvedValue(CUSTOMER_FULL);
  mockProductList.mockResolvedValue([]);
  mockProductListCategories.mockResolvedValue([]);
  mockPricingListByProduct.mockResolvedValue([]);
  mockInvoiceCreate.mockResolvedValue({ id: 501, invoice_number: "INV-000501" });
  mockInvoiceBulkSetItems.mockResolvedValue({});
  mockInvoiceGet.mockResolvedValue({ id: 501, invoice_number: "INV-000501", status: "draft" });
  mockInvoiceSendEmail.mockResolvedValue({ email_delivered: true });
  mockInvoiceUpdate.mockResolvedValue({ id: 501 });
});

describe("CreateInvoiceWizard — manual line items", () => {
  it("a free-text line (no catalogue product) is submitted with its description, quantity, price, tax and discount", async () => {
    renderWizard();
    await selectCustomer();
    await advanceToActionsStep({ description: "mouse", quantity: "2", unitPrice: "344", tax: "18", discount: "5" });

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() => expect(mockInvoiceBulkSetItems).toHaveBeenCalledTimes(1));
    const [, items] = mockInvoiceBulkSetItems.mock.calls[0];
    expect(items).toHaveLength(1);
    expect(items[0].product_id).toBeUndefined(); // never an invented product id
    expect(items[0]).toMatchObject({
      description: "mouse", quantity: 2, unit_price: 344, tax_percentage: 18, discount_percentage: 5,
    });
  });
});

describe("CreateInvoiceWizard — a failed line-item save is retry-safe", () => {
  it("keeps the form, says the draft exists, and the retry reuses it instead of creating a second invoice", async () => {
    mockInvoiceBulkSetItems.mockRejectedValueOnce({ detail: "Something went wrong on the server. Please try again later." });
    const { onCreated } = renderWizard();
    await selectCustomer();
    await advanceToActionsStep();

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(await screen.findByText(/INV-000501 was created as a draft, but its line items could not be saved/i)).toBeTruthy();
    expect(mockInvoiceCreate).toHaveBeenCalledTimes(1);
    expect(onCreated).not.toHaveBeenCalled();
    // The wizard is still open on the save step with the data intact.
    expect(screen.getByRole("button", { name: /^save$/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(mockInvoiceCreate).toHaveBeenCalledTimes(1); // no duplicate invoice
    expect(mockInvoiceBulkSetItems).toHaveBeenCalledTimes(2);
    expect(mockInvoiceBulkSetItems.mock.calls[1][0]).toBe(501);
  });

  it("sends an Idempotency-Key with the create request", async () => {
    renderWizard();
    await selectCustomer();
    await advanceToActionsStep();
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() => expect(mockInvoiceCreate).toHaveBeenCalledTimes(1));
    const opts = mockInvoiceCreate.mock.calls[0][1];
    expect(opts.headers["Idempotency-Key"]).toBeTruthy();
  });

  it("Save & Send: an email failure keeps the saved invoice and creates nothing twice", async () => {
    mockInvoiceSendEmail.mockRejectedValueOnce({ detail: "SMTP unavailable." });
    const { onCreated } = renderWizard();
    await selectCustomer();
    await advanceToActionsStep();

    fireEvent.click(screen.getByRole("button", { name: /save & send/i }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(mockInvoiceCreate).toHaveBeenCalledTimes(1);
    expect(mockInvoiceBulkSetItems).toHaveBeenCalledTimes(1);
    expect(mockInvoiceSendEmail).toHaveBeenCalledTimes(1);
  });

  it("Save & Send: when line items fail, no email is sent", async () => {
    mockInvoiceBulkSetItems.mockRejectedValueOnce(new Error("boom"));
    renderWizard();
    await selectCustomer();
    await advanceToActionsStep();
    fireEvent.click(screen.getByRole("button", { name: /save & send/i }));
    expect(await screen.findByText(/line items could not be saved/i)).toBeTruthy();
    expect(mockInvoiceSendEmail).not.toHaveBeenCalled();
  });
});
