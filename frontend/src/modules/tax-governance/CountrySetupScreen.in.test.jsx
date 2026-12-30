import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// India: the same "Set up a country" page with the GSTIN, States, service codes (SAC) and a number series for each company.

const m = vi.hoisted(() => ({ detail: vi.fn(), entity: vi.fn(), update: vi.fn(), products: vi.fn(), numbering: vi.fn() }));
vi.mock("./governanceService", () => ({
  listSetupCountries: vi.fn().mockResolvedValue({ items: [
    { country: "IN", name: "India", status: "ready", missing: [] }, { country: "GB", name: "United Kingdom", status: "ready", missing: [] }] }),
  getCountrySetup: (...a) => m.detail(...a),
  createLegalEntity: (...a) => m.entity(...a), updateLegalEntity: (...a) => m.update(...a),
  proposeSetupProducts: (...a) => m.products(...a), setEntityNumbering: (...a) => m.numbering(...a),
  listSetupTaxCodes: vi.fn().mockResolvedValue({ items: [{ tax_code_id: 3, code: "DIG", name: "Digital services", supply_category: "DIGITAL" }] }),
  confirmSetupCustomers: vi.fn(), recordSetupRegistration: vi.fn(), requestSetupSaleTypes: vi.fn(),
  listLegalEntities: vi.fn().mockResolvedValue({ items: [] }), listPeople: vi.fn().mockResolvedValue({ items: [] }),
}));
vi.mock("./MigrationPanel", () => ({ default: () => null }));

import { CountrySetupScreen } from "./CountrySetupScreen";

const COMPANY = { id: 9, name: "Test India Pvt Ltd", country_code: "IN", tax_regime: "LEGACY_MANUAL" };
const DETAIL = {
  country: "IN", name: "India", status: "ready", missing: [],
  config: { name: "India", in_name: "India", tax_label: "GST", number_label: "GSTIN", number_hint: "15 characters", checker: "the GST portal",
    currency: "INR", sale_types: [], needs_state: true, needs_sac: true, company_note: "Check turnover first.", customers_note: "Record the GSTIN check.",
    sales_note: "Sales within the State are held." },
  companies: [COMPANY], company: { ...COMPANY, missing_fields: [], in_country: true },
  steps: {
    company: { done: true }, registration: { done: false, record: null, checked_with: null, checker_on: false },
    sale_types: { done: false, items: [] },
    products: { done: false, total: 1, missing: 1, items: [{ product_id: 7, name: "SaaS plan", state: "missing", current_tax_code_id: 3 }] },
    customers: { done: false, total: 1, missing: 1, warning_only: true, items: [{ customer_id: 5, name: "Buyer", suggested: { country_code: "IN", address_text: null } }] },
    review: { done: false, migration_enabled: true, migration: null, governed: false,
      numbering: { message: "Another company already uses IV.", can_change: true, max_length: 2, suggested: { invoice: "I2", credit_note: "C2" } } },
  },
};

async function chooseIndia() {
  render(<MemoryRouter><CountrySetupScreen user={{ role: "org_admin" }} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("radio", { name: /India/ }));
  fireEvent.change(await screen.findByLabelText("Company"), { target: { value: "9" } });
  await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("IN", "9"));
}

beforeEach(() => { vi.clearAllMocks(); m.detail.mockResolvedValue(DETAIL); });
afterEach(() => cleanup());

describe("Set up India", () => {
  it("shows the notes and uses Indian words", async () => {
    // the sales note belongs to step 4, which opens when a GSTIN is recorded
    m.detail.mockResolvedValue({ ...DETAIL, steps: { ...DETAIL.steps, registration: { done: true, record: { number: "04AAAAA0000A1ZA", state: "approved" }, checked_with: null, checker_on: false } } });
    await chooseIndia();
    for (const note of ["Check turnover first.", "Record the GSTIN check.", "Sales within the State are held."])
      expect(document.body.textContent).toContain(note);
    expect(screen.getByLabelText("PIN code")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/the India[^n]|VAT|Postcode/);
  });

  it("asks for the missing State with a list", async () => {
    m.update.mockResolvedValue({});
    m.detail.mockResolvedValue({ ...DETAIL, company: { ...DETAIL.company, missing_fields: ["State"] } });
    await chooseIndia();
    expect(screen.getByLabelText(/GSTIN/, { selector: "input" })).toBeInTheDocument();
    const [state] = await screen.findAllByLabelText(/State or Union territory/);
    expect(state.tagName).toBe("SELECT");
    fireEvent.change(state, { target: { value: "CH" } });
    fireEvent.submit(state.closest("form"));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ subdivision_code: "CH" })));
  });

  it("sends the service code with the tax code the product already has, and only a valid one", async () => {
    m.products.mockResolvedValue({ items: [{ product_id: 7, result: "created" }] });
    await chooseIndia();
    const sac = await screen.findByLabelText("SAC for SaaS plan");
    const send = screen.getByRole("button", { name: "Send tax codes for approval", hidden: true });
    fireEvent.change(sac, { target: { value: "123456" } });
    expect(sac).toHaveAttribute("aria-invalid", "true");
    fireEvent.click(send);
    expect(m.products).not.toHaveBeenCalled();
    fireEvent.change(sac, { target: { value: "998314" } });
    fireEvent.click(send);
    await waitFor(() => expect(m.products).toHaveBeenCalled());
    expect(JSON.stringify(m.products.mock.calls[0])).toContain('{"product_id":7,"tax_code_id":3,"hsn_sac_code":"998314"}');
  });

  it("gives the company its own short invoice and credit note series", async () => {
    m.numbering.mockResolvedValue({});
    await chooseIndia();
    fireEvent.click(screen.getByRole("button", { name: "Use I2 and C2", hidden: true }));
    fireEvent.click(screen.getByRole("button", { name: "Save series", hidden: true }));
    await waitFor(() => expect(m.numbering.mock.calls[0][1]).toEqual({ invoice_series_code: "I2", credit_note_series_code: "C2" }));
  });
});
