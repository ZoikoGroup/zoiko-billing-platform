// D-UKD-15: on a governed company's quotation nobody types a VAT rate; the server works it out on save. A held
// quotation is never sent (it stays a draft and its page says why). A manual company's quotation is unchanged.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import userEvent from "@testing-library/user-event";

const mockQuoteCreate = vi.fn();
const mockQuoteAddItems = vi.fn();
const mockQuoteRecalculate = vi.fn();
const mockQuoteSend = vi.fn();
const mockEnsure = vi.fn();
const mockListLegalEntities = vi.fn();

vi.mock("../../tax-governance/governanceService", () => ({
  listLegalEntities: (...a) => mockListLegalEntities(...a),
}));
vi.mock("../../../service/billingService", () => ({
  quoteApi: {
    create: (...a) => mockQuoteCreate(...a), addItems: (...a) => mockQuoteAddItems(...a),
    recalculate: (...a) => mockQuoteRecalculate(...a), send: (...a) => mockQuoteSend(...a),
  },
  customerApi: {
    search: vi.fn().mockResolvedValue([{ id: 7, display_name: "Rockstar", email: "r@example.com" }]),
    get: vi.fn().mockResolvedValue({ id: 7, display_name: "Rockstar", email: "r@example.com", currency: "GBP" }),
  },
  productApi: { list: vi.fn().mockResolvedValue([]), get: vi.fn(), listCategories: vi.fn().mockResolvedValue([]) },
  pricingApi: { listByProduct: vi.fn().mockResolvedValue([]), resolvePrice: vi.fn() },
  settingsApi: { get: vi.fn().mockResolvedValue({ quote_prefix: "QT-", default_currency: "GBP" }),
    getExchangeRatePair: vi.fn().mockResolvedValue({ rate: 1 }) },
  governedTaxApi: { ensureQuotationQuote: (...a) => mockEnsure(...a) },
}));

import QuotationCreateWizardPage from "./quotation-create";

const E = (id, over = {}) => ({ id, entity_code: `E${id}`, legal_name: `Entity ${id} Ltd`, country_code: "GB",
  is_active: true, is_default: false, ...over });
const GOV = E(1, { is_default: true, tax_regime: "governed", legal_name: "Zoiko Local Demo Ltd" });
const MANUAL = E(1, { is_default: true, tax_regime: "legacy_manual" });

const renderWizard = () => render(
  <MemoryRouter initialEntries={["/billing/quotations/create"]}>
    <Routes>
      <Route path="/billing/quotations/create" element={<QuotationCreateWizardPage />} />
      <Route path="/billing/quotations/:id" element={<p>Quotation detail</p>} />
    </Routes>
  </MemoryRouter>
);
const next = () => fireEvent.click(screen.getByRole("button", { name: /^Next/ }));

async function toLines(user) {
  await user.type(screen.getByLabelText(/search customer by name/i), "Rock");
  fireEvent.click(await screen.findByRole("button", { name: /Rockstar/ }));
  await screen.findByText("r@example.com • GBP");
  next();
  await screen.findByText("Quote Number");
  next();
  const item = await screen.findByText("Description *");
  fireEvent.change(item.parentElement.querySelector("input"), { target: { value: "Game" } });
  fireEvent.change(screen.getByText("Unit Price *").parentElement.querySelector("input"), { target: { value: "500" } });
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  mockQuoteCreate.mockResolvedValue({ id: 42 });
  mockQuoteAddItems.mockResolvedValue({});
  mockQuoteRecalculate.mockResolvedValue({});
  mockQuoteSend.mockResolvedValue({});
});

describe("Quotation create: governed VAT", () => {
  it("a governed company has no VAT rate to type, and the preview never shows 0% VAT", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [GOV] });
    const user = userEvent.setup();
    renderWizard();
    await toLines(user);
    expect(await screen.findByTestId("quote-line-vat-auto")).toHaveTextContent("Worked out on save");
    expect(screen.queryByText("Tax %")).toBeNull();
    next(); next();
    expect(await screen.findByTestId("quote-preview-tax")).toHaveTextContent("Worked out when you save");
    expect(screen.getAllByText("Total before VAT").length).toBeGreaterThan(0);
    expect(screen.getByText("Auto")).toBeInTheDocument();             // the VAT column; "0%" there is the discount
  });

  it("Save & Send: worked-out VAT is sent; held VAT keeps the quotation as a draft", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [GOV] });
    for (const [held, sends] of [[false, 1], [true, 0]]) {
      cleanup();
      mockQuoteSend.mockClear();
      mockEnsure.mockResolvedValue({ action: held ? "reused" : "created", held });
      const user = userEvent.setup();
      renderWizard();
      await toLines(user);
      next(); next(); next();
      await screen.findByText("Finalize Quotation");
      fireEvent.click(screen.getByRole("button", { name: "Save & Send" }));
      expect(await screen.findByText("Quotation detail")).toBeInTheDocument();
      expect(mockEnsure).toHaveBeenCalledWith(42);
      expect(mockQuoteSend).toHaveBeenCalledTimes(sends);
    }
  });

  it("a manual company keeps the Tax % field and never calls the VAT endpoint", async () => {
    mockListLegalEntities.mockResolvedValue({ items: [MANUAL] });
    const user = userEvent.setup();
    renderWizard();
    await toLines(user);
    expect(screen.getByText("Tax %")).toBeInTheDocument();
    expect(screen.queryByTestId("quote-line-vat-auto")).toBeNull();
    next(); next(); next();
    await screen.findByText("Finalize Quotation");
    fireEvent.click(screen.getByRole("button", { name: "Save & Send" }));
    await waitFor(() => expect(mockQuoteSend).toHaveBeenCalledWith(42));
    expect(mockEnsure).not.toHaveBeenCalled();
  });
});
