import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import userEvent from "@testing-library/user-event";

// UK Part C, C3: a contract's document discount is entered, saved, loaded and shown, and the preview is the figure
// the server stores (contract.value) and invoices: 100 + 20% VAT with a 10% contract discount = 110.00 with the
// tenant's billing.discount_before_tax flag off, 108.00 with it on.

const m = vi.hoisted(() => ({
  create: vi.fn(), setItems: vi.fn(), activate: vi.fn(), get: vi.fn(), getItems: vi.fn(), update: vi.fn(),
  config: { discount_before_tax: false },
}));
vi.mock("../../../service/billingService", () => ({
  contractApi: {
    create: (...a) => m.create(...a), setItems: (...a) => m.setItems(...a), activate: (...a) => m.activate(...a),
    get: (...a) => m.get(...a), getItems: (...a) => m.getItems(...a), update: (...a) => m.update(...a),
    createAmendment: vi.fn(), listAmendments: vi.fn().mockResolvedValue([]),
  },
  customerApi: {
    search: () => Promise.resolve([{ id: 7, display_name: "Helix Biotech", email: "helix@example.com" }]),
    get: () => Promise.resolve({ id: 7, display_name: "Helix Biotech", email: "helix@example.com", currency: "GBP" }),
  },
  productApi: { list: vi.fn().mockResolvedValue([]), get: vi.fn(), listCategories: vi.fn().mockResolvedValue([]) },
  pricingApi: { listByProduct: vi.fn().mockResolvedValue([]), resolvePrice: vi.fn().mockRejectedValue(new Error("none")) },
  settingsApi: { get: () => Promise.resolve({ contract_prefix: "CTR-", default_currency: "GBP" }) },
  quoteApi: { list: vi.fn().mockResolvedValue([]), listItems: vi.fn().mockResolvedValue([]) },
  invoiceApi: { list: vi.fn().mockResolvedValue([]) },
  subscriptionApi: { list: vi.fn().mockResolvedValue([]) },
  auditApi: { list: vi.fn().mockResolvedValue([]) },
}));
vi.mock("../../../service/billingConfigCache", async (importOriginal) => ({
  ...(await importOriginal()),
  loadGlobalBillingConfig: () => Promise.resolve(m.config),
}));
vi.mock("../../../components/billing-shared", async (importOriginal) => ({
  ...(await importOriginal()),
  ProductSelector: () => null,
  BulkProductPickerModal: () => null,
}));

import { summarizeDocumentTotals } from "../utils/calculation-engine";
import ContractCreateWizardPage from "./contract-create";
import ContractEditPage from "./contract-edit";
import ContractDetailPage from "./contract-detail";

const line = (price, tax = 20, extra = {}) => ({ quantity: 1, unit_price: price, discount_percentage: 0, tax_percentage: tax, ...extra });

beforeEach(() => {
  vi.clearAllMocks();
  m.config = { discount_before_tax: false };
  m.create.mockResolvedValue({ id: 31 });
  m.setItems.mockResolvedValue({});
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());

// ── the shared calculation: same figures as the server (tests/test_uk_c3_contract_discount.py) ─────────────────

describe("summarizeDocumentTotals", () => {
  it.each([
    ["one line, flag off", [line(100)], 10, false, 20, 110],
    ["one line, flag on", [line(100)], 10, true, 18, 108],
    ["mixed rates, flag off", [line(100), line(100, 0)], 10, false, 20, 200],
    ["mixed rates, flag on", [line(100), line(100, 0)], 10, true, 18, 198],
    ["VAT-inclusive, no discount", [line(120, 20, { is_tax_inclusive: true })], 0, false, 20, 120],
    ["VAT-inclusive, flag off", [line(120, 20, { is_tax_inclusive: true })], 10, false, 20, 110],
    ["VAT-inclusive, flag on", [line(120, 20, { is_tax_inclusive: true })], 10, true, 18, 108],
  ])("%s", (_, items, pct, on, tax, total) => {
    const doc = summarizeDocumentTotals(items, pct, { discountBeforeTax: on });
    expect(doc.tax).toBe(tax);
    expect(doc.total).toBe(total);
  });

  it("without a discount the total is the sum of the rounded lines", () => {
    const doc = summarizeDocumentTotals([line(33.33), line(66.67, 20, { discount_percentage: 12.5 })], 0);
    expect(doc.documentDiscount).toBe(0);
    // 33.33 + 6.67 and (66.67 less 12.5% = 58.34) + 11.67, each line rounded first
    expect(doc.total).toBe(110.01);
  });
});

// ── create ──────────────────────────────────────────────────────────────────────────────────────────────────────

const next = () => fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
const field = (label) => screen.getByText(label).parentElement.querySelector("input");

async function createToPricing() {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/billing/contracts/create"]}>
      <Routes>
        <Route path="/billing/contracts/create" element={<ContractCreateWizardPage />} />
        <Route path="/billing/contracts/:id" element={<p>Contract detail</p>} />
        <Route path="/billing/contracts" element={<p>Contracts list</p>} />
      </Routes>
    </MemoryRouter>
  );
  await user.type(screen.getByLabelText(/search customer by name/i), "Helix");
  fireEvent.click(await screen.findByRole("button", { name: /Helix Biotech/ }));
  await screen.findByText("helix@example.com • GBP");
  next();
  fireEvent.change((await screen.findByText("Contract Name *")).parentElement.querySelector("input"), { target: { value: "Support" } });
  next();
  await screen.findByText("Description");
  fireEvent.change(field("Description"), { target: { value: "Support" } });
  fireEvent.change(field("Unit Price"), { target: { value: "100" } });
  fireEvent.change(field("Tax %"), { target: { value: "20" } });
  next();
  return screen.findByTestId("contract-discount");
}

const grandTotal = () => screen.getByText("Grand Total").parentElement.lastChild.textContent;

describe("contract create", () => {
  it.each([[false, "110.00"], [true, "108.00"]])("flag %s: the preview total is the server's (%s) and the discount is sent", async (on, total) => {
    m.config = { discount_before_tax: on };
    const input = await createToPricing();
    fireEvent.change(input, { target: { value: "10" } });
    await waitFor(() => expect(grandTotal()).toContain(total));
    next(); next(); next();
    fireEvent.click(await screen.findByRole("button", { name: /Save as Draft/ }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0].discount_percentage).toBe(10);
  });

  it("no discount entered sends 0 and the total is the plain sum", async () => {
    await createToPricing();
    expect(grandTotal()).toContain("120.00");
    next(); next(); next();
    fireEvent.click(await screen.findByRole("button", { name: /Save as Draft/ }));
    await waitFor(() => expect(m.create).toHaveBeenCalledTimes(1));
    expect(m.create.mock.calls[0][0].discount_percentage).toBe(0);
  });
});

// ── edit ────────────────────────────────────────────────────────────────────────────────────────────────────────

async function openEdit(discount) {
  m.get.mockResolvedValue({ id: 5, contract_name: "Acme MSA", contract_number: "CTR-0005", status: "draft", start_date: "2026-01-01",
    currency: "GBP", discount_percentage: discount });
  m.getItems.mockResolvedValue([{ id: 11, line_number: 1, description: "Support", quantity: 1, unit_price: 100, discount_percentage: 0, tax_percentage: 20 }]);
  render(
    <MemoryRouter initialEntries={["/billing/contracts/5/edit"]}>
      <Routes>
        <Route path="/billing/contracts/:id/edit" element={<ContractEditPage />} />
        <Route path="/billing/contracts/:id" element={<p>Contract detail</p>} />
      </Routes>
    </MemoryRouter>
  );
  await screen.findByText("Edit Acme MSA");
}

describe("contract edit", () => {
  it("loads the stored discount and shows the matching total", async () => {
    await openEdit("10.00");
    expect(screen.getByTestId("contract-discount")).toHaveValue(10);
    await waitFor(() => expect(screen.getByTestId("grand-total").textContent).toContain("110.00"));
  });

  it("a changed discount updates the total and is saved", async () => {
    await openEdit("0");
    await waitFor(() => expect(screen.getByTestId("grand-total").textContent).toContain("120.00"));
    fireEvent.change(screen.getByTestId("contract-discount"), { target: { value: "10" } });
    await waitFor(() => expect(screen.getByTestId("grand-total").textContent).toContain("110.00"));
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/ }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][1].discount_percentage).toBe(10);
  });
});

// ── detail ──────────────────────────────────────────────────────────────────────────────────────────────────────

describe("contract detail", () => {
  it.each([[false, "110.00"], [true, "108.00"]])("flag %s: shows the contract discount and the total %s", async (on, total) => {
    m.config = { discount_before_tax: on };
    m.get.mockResolvedValue({ id: 5, contract_name: "Acme MSA", contract_number: "CTR-0005", status: "active", start_date: "2026-01-01",
      currency: "GBP", discount_percentage: "10.00", value: total, customer_id: 7 });
    m.getItems.mockResolvedValue([{ id: 11, line_number: 1, description: "Support", quantity: 1, unit_price: 100, discount_percentage: 0,
      tax_percentage: 20, discount_amount: 0, tax_amount: 20 }]);
    render(
      <MemoryRouter initialEntries={["/billing/contracts/5"]}>
        <Routes><Route path="/billing/contracts/:id" element={<ContractDetailPage />} /></Routes>
      </MemoryRouter>
    );
    fireEvent.click(await screen.findByRole("button", { name: /^Pricing$/ }));
    const row = await screen.findByTestId("contract-discount-row");
    expect(row.textContent).toContain("10%");
    await waitFor(() => expect(screen.getByTestId("pricing-total").textContent).toContain(total));
    expect(screen.getAllByText(/contract discount/i).length).toBeGreaterThan(0);
  });
});
