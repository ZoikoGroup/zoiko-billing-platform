import { parseTypedDate } from "../../../utils/dateText";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// UK Part D, D1 and D2: a GOVERNED issuing company gets a tax date field, no typed tax, and its VAT worked out after save.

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

const mockListLegalEntities = vi.fn();
const mockEnsureQuote = vi.fn();
vi.mock("../../tax-governance/governanceService", () => ({
  listLegalEntities: (...args) => mockListLegalEntities(...args),
}));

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
  },
  governedTaxApi: {
    ensureQuote: (...args) => mockEnsureQuote(...args),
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

async function addLineItem({ description, quantity, unitPrice }) {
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
  await waitForProductSelectorToSettle();
}

// Drives the wizard from a freshly-selected customer (step 1) all the way to
// step 7 ("Actions"), filling in one valid line item along the way.
async function advanceToActionsStep() {
  clickNext(); // step 1 -> 2 (customer already selected)
  await screen.findByLabelText(/invoice date/i);
  clickNext(); // step 2 -> 3
  await addLineItem({ description: "Consulting Services", quantity: "3", unitPrice: "150" });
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
  mockEnsureQuote.mockResolvedValue({ action: "created" });
});

const E = (id, over = {}) => ({ id, entity_code: `E${id}`, legal_name: `Entity ${id} Ltd`, country_code: "GB", is_active: true, is_default: false, ...over });

async function goToDetailsStep() {
  await selectCustomer();
  clickNext();
  await screen.findByLabelText(/invoice date/i);
}

async function finishAndSave() {
  clickNext();
  await addLineItem({ description: "Consulting Services", quantity: "3", unitPrice: "150" });
  clickNext(); await screen.findByLabelText(/global discount/i);
  clickNext(); await screen.findByText(/Line Items \(1\)/i);
  clickNext(); clickNext();
  await screen.findByText(/Ready to Save/i);
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
  await waitFor(() => expect(mockInvoiceCreate).toHaveBeenCalledTimes(1));
  return mockInvoiceCreate.mock.calls[0][0];
}


const GOV = E(1, { is_default: true, tax_regime: "governed", legal_name: "Albion Cloud Ltd" });
const MANUAL = E(1, { is_default: true, tax_regime: "legacy_manual" });

async function toLineItems() {
  clickNext();
  fireEvent.click(screen.getByRole("button", { name: /add line item/i }));
  await screen.findByLabelText(/description for item 1/i);
}

describe("CreateInvoiceWizard: governed tax (UK Part D)", () => {
  it("shows the tax date, prefilled from the invoice date and kept in step until changed", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [GOV] });
    renderWizard();
    await goToDetailsStep();
    const taxDate = await screen.findByLabelText(/tax date \(tax point\)/i);
    const issue = screen.getByLabelText(/invoice date/i);
    expect(taxDate).toHaveValue(issue.value);
    fireEvent.change(issue, { target: { value: "2026-12-01" } });
    expect(taxDate).toHaveValue("1 Dec 2026");                          // follows the invoice date
    fireEvent.change(taxDate, { target: { value: "2026-11-30" } }); fireEvent.blur(taxDate);
    fireEvent.change(issue, { target: { value: "2026-12-05" } });
    expect(taxDate).toHaveValue("30 Nov 2026");                         // the user's choice is kept
    expect(screen.getByText(/decides which VAT rate applies/i)).toBeInTheDocument();
  });

  it("replaces the tax % input with a plain note and sends no typed tax", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [GOV] });
    renderWizard();
    await goToDetailsStep();
    await toLineItems();
    expect(screen.queryByLabelText(/tax for item 1/i)).not.toBeInTheDocument();
    expect(screen.getByTestId("governed-line-vat-0")).toHaveTextContent("VAT is worked out automatically");
  });

  it("shows no manual-tax warning on any step; a hand-typed line is warned about; the preview shows no total as final (76, 77)", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [{ ...GOV, address_line1: "1 Test Street", city: "London", postal_code: "EC1A 1AA",
      primary_tax_id: "••••6789", primary_tax_id_type: "VAT" }] });
    mockSettingsGetConfig.mockResolvedValue({ ...ORG_SETTINGS, company_name: "Parent Org India", address_line1: "9 Parent Road" });
    renderWizard();
    await goToDetailsStep();
    clickNext();
    await addLineItem({ description: "Consulting Services", quantity: "1", unitPrice: "100" });
    expect(screen.getByTestId("governed-tax-note")).toHaveTextContent("VAT is worked out when you save");
    expect(screen.getByTestId("typed-line-warning")).toHaveTextContent(/Line 1 was typed by hand, so it has no tax code and the VAT will be held/);
    expect(screen.queryByText(/Default Tax Rate/i)).toBeNull();
    clickNext(); await screen.findByLabelText(/global discount/i);
    clickNext(); await screen.findByText(/Line Items \(1\)/i);
    expect(screen.queryByText(/No default tax rate configured/)).toBeNull();
    expect(screen.queryByText(/tax rates available/)).toBeNull();
    clickNext();
    expect(await screen.findByTestId("preview-vat-later")).toHaveTextContent("VAT is worked out when you save");
    expect(screen.getByText("Total before VAT")).toBeInTheDocument();
    expect(screen.getByText("Albion Cloud Ltd")).toBeInTheDocument();
    expect(screen.getByText(/1 Test Street/)).toBeInTheDocument();
    expect(screen.queryByText(/Parent Org India|9 Parent Road/)).toBeNull();
  });

  it("starts on the customer's Billed by company, and keeps what the user picks (82)", async () => {
    const OTHER = E(2, { legal_name: "Harbour Pty Ltd", country_code: "AU" });
    mockListLegalEntities.mockResolvedValue({ items: [GOV, OTHER] });
    mockCustomerGet.mockResolvedValue({ ...CUSTOMER_FULL, billed_by_entity_id: 2 });
    renderWizard();
    await goToDetailsStep();
    const picker = await screen.findByLabelText("Issuing company");
    await waitFor(() => expect(picker).toHaveValue("2"));
    fireEvent.change(picker, { target: { value: "1" } });
    await waitFor(() => expect(picker).toHaveValue("1"));
    clickBack(); clickNext();
    expect(await screen.findByLabelText("Issuing company")).toHaveValue("1");
    const body = await finishAndSave();
    expect(body.seller_entity_id).toBe(1);
    expect(JSON.stringify(body)).not.toMatch(/seller_picked|billed_by/);
  });

  it("sends the tax date and works the VAT out once after the lines are saved", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [GOV] });
    renderWizard();
    await goToDetailsStep();
    const issueDate = parseTypedDate(screen.getByLabelText(/invoice date/i).value).iso;
    const payload = await finishAndSave();
    expect(payload.tax_date).toBe(issueDate);
    await waitFor(() => expect(mockEnsureQuote).toHaveBeenCalledTimes(1));
    expect(mockEnsureQuote).toHaveBeenCalledWith(501);
    const items = mockInvoiceBulkSetItems.mock.calls[0][1];
    expect(items.every((i) => i.tax_percentage === 0)).toBe(true);
    expect(mockInvoiceBulkSetItems.mock.invocationCallOrder[0]).toBeLessThan(mockEnsureQuote.mock.invocationCallOrder[0]);
  });

  it("a manual-tax company is unchanged: tax % input, no tax date, no automatic VAT", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [MANUAL] });
    renderWizard();
    await goToDetailsStep();
    expect(screen.queryByLabelText(/tax date \(tax point\)/i)).not.toBeInTheDocument();
    const payload = await finishAndSave();
    expect(payload).not.toHaveProperty("tax_date");
    expect(mockEnsureQuote).not.toHaveBeenCalled();
  });
  async function toTotals(entity) {
    mockListLegalEntities.mockResolvedValue({ items: [entity] });
    renderWizard();
    await goToDetailsStep();
    clickNext();
    await addLineItem({ description: "Consulting Services", quantity: "1", unitPrice: "100" });
    clickNext();
    await screen.findByLabelText(/global discount/i);
  }

  it("hides the manual tax-rate picker for a governed company", async () => {
    await toTotals(GOV);
    expect(screen.getByTestId("governed-tax-rate-note")).toHaveTextContent("No rate to choose");
    expect(screen.queryByLabelText("Tax rate")).not.toBeInTheDocument();
    expect(screen.queryByText(/tax rates found/i)).not.toBeInTheDocument();
  });

  it("keeps the manual tax-rate picker for a manual-tax company", async () => {
    await toTotals(MANUAL);
    expect(screen.getByLabelText("Tax rate")).toBeInTheDocument();
    expect(screen.queryByTestId("governed-tax-rate-note")).not.toBeInTheDocument();
  });
});
