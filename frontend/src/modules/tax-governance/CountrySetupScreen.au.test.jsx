import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Australia pilot: the same "Set up a country" page with Australian words, states and the ABN.

const m = vi.hoisted(() => ({ detail: vi.fn(), entity: vi.fn(), customers: vi.fn() }));
vi.mock("./governanceService", () => ({
  listSetupCountries: vi.fn().mockResolvedValue({ items: [
    { country: "AU", name: "Australia", status: "ready", missing: [] }, { country: "GB", name: "United Kingdom", status: "ready", missing: [] }] }),
  getCountrySetup: (...a) => m.detail(...a),
  createLegalEntity: (...a) => m.entity(...a),
  confirmSetupCustomers: (...a) => m.customers(...a),
  listSetupTaxCodes: vi.fn().mockResolvedValue({ items: [] }),
  recordSetupRegistration: vi.fn(), requestSetupSaleTypes: vi.fn(), proposeSetupProducts: vi.fn(), updateLegalEntity: vi.fn(),
  setEntityNumbering: vi.fn(), listLegalEntities: vi.fn().mockResolvedValue({ items: [] }), listPeople: vi.fn().mockResolvedValue({ items: [] }),
}));
vi.mock("./MigrationPanel", () => ({ default: () => null }));

import { CountrySetupScreen } from "./CountrySetupScreen";

const DETAIL = {
  country: "AU", name: "Australia", status: "ready", missing: [],
  config: { name: "Australia", in_name: "Australia", tax_label: "GST", number_label: "Australian business number (ABN)",
    number_hint: "11 digits", checker: "the Australian Business Register", sale_types: [] },
  companies: [{ id: 9, name: "Wattle Pty Ltd", country_code: "AU", tax_regime: "LEGACY_MANUAL" }],
  company: { id: 9, name: "Wattle Pty Ltd", country_code: "AU", tax_regime: "LEGACY_MANUAL", missing_fields: [], in_country: true },
  steps: {
    company: { done: true }, registration: { done: false, record: null, checked_with: null, checker_on: false },
    sale_types: { done: false, items: [] }, products: { done: true, total: 0, missing: 0, items: [] },
    customers: { done: false, total: 1, missing: 1, warning_only: true, items: [{ customer_id: 5, name: "Buyer", suggested: { country_code: "AU", address_text: null } }] },
    review: { done: false, migration_enabled: true, migration: null, governed: false },
  },
};

async function chooseAustralia() {
  render(<MemoryRouter><CountrySetupScreen user={{ role: "org_admin" }} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("radio", { name: /Australia/ }));
  fireEvent.change(await screen.findByLabelText("Company"), { target: { value: "9" } });
  await waitFor(() => expect(m.detail).toHaveBeenLastCalledWith("AU", "9"));
}

beforeEach(() => { vi.clearAllMocks(); m.detail.mockResolvedValue(DETAIL); });
afterEach(() => cleanup());

describe("Set up Australia", () => {
  it("can be chosen, asks for an ABN and never says 'the Australia' or VAT", async () => {
    await chooseAustralia();
    expect(screen.getByLabelText(/Australian business number \(ABN\)/, { selector: "input" })).toBeInTheDocument();
    expect(document.body.textContent).toContain("issues your invoices in Australia.");
    expect(document.body.textContent).not.toMatch(/the Australia[^n]|VAT/);
  });

  it("adds a company with its state", async () => {
    m.entity.mockResolvedValue({ id: 9 });
    await chooseAustralia();
    fireEvent.click(screen.getByRole("button", { name: "Add a company in Australia", hidden: true }));
    const form = screen.getByRole("form", { name: "New company", hidden: true });
    const put = (label, value) => fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    put(/Legal name/, "Banksia Pty Ltd"); put(/Short code \(for example AU1\)/, "AU2"); put(/Street address/, "1 George Street");
    put(/Town or city/, "Sydney"); put(/Postcode/, "2000"); put(/State or territory/, "NSW");
    fireEvent.submit(form);
    fireEvent.click(within(screen.getByTestId("company-summary")).getByRole("button", { name: "Add company", hidden: true }));
    await waitFor(() => expect(m.entity).toHaveBeenCalledWith(expect.objectContaining({ country_code: "AU", subdivision_code: "NSW" })));
  });

  it("offers Australian states for a customer and drops the state when the country changes", async () => {
    m.customers.mockResolvedValue({ items: [{ customer_id: 5, result: "created", warnings: [] }] });
    await chooseAustralia();
    const states = screen.getByLabelText("State or territory");
    fireEvent.change(states, { target: { value: "VIC" } });
    expect(states).toHaveValue("VIC");
    fireEvent.click(screen.getByRole("button", { name: "Change country", hidden: true }));     // the customer's own country is never asked again
    fireEvent.change(screen.getByLabelText("Country code"), { target: { value: "GB" } });
    expect(screen.getByLabelText("UK region")).toHaveValue("");
    expect(screen.queryByLabelText("State or territory")).toBeNull();
  });
});
