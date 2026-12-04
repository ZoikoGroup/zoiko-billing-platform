import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// Tax Settings: one editable setting (the default tax rate the server applies
// to new lines), the Tax-tab calculation settings shown read-only with a link,
// an unusable saved rate blocks Save, and Save sends only default_tax_rate_id.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), list: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
  taxApi: { list: (...a) => m.list(...a) },
}));

import TaxSettingsPage, { validateTaxSettings, taxExample, isUsableRate } from "./settings";

const RATES = [
  { id: 7, name: "GST 18%", rate: 18, is_active: true, jurisdiction: "IN", currency_code: "INR", is_default: false },
  { id: 8, name: "Standard VAT", rate: 20, is_active: true, jurisdiction: "UK", currency_code: null, is_default: true },
  { id: 9, name: "Old rate", rate: 5, is_active: false, jurisdiction: "XX", is_default: false },
];
const SAVED = {
  default_tax_rate_id: null, tax_label: "GST", tax_number: "29ABCDE1234F1Z5", tax_id_label: "GSTIN",
  tax_calculation_method: "exclusive", is_tax_inclusive_default: false, enable_auto_tax_calculation: true,
  tax_rounding_method: "per_line", show_tax_on_invoice: true, default_tax_rate: "12",
};

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(SAVED);
  m.list.mockResolvedValue({ items: RATES });
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());
const renderPage = () => render(<TaxSettingsPage />);
const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Tax Settings layout", () => {
  it("shows two sections, one editor, and the Tax-tab values read-only with links", async () => {
    renderPage();
    await screen.findByLabelText("Default Tax Rate");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Default rate", "How tax is calculated"]);
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByTestId("tax-method")).toHaveTextContent("Excluding tax");
    expect(screen.getByTestId("auto-tax")).toHaveTextContent("On");
    expect(screen.getByTestId("tax-rounding")).toHaveTextContent("On each line");
    expect(screen.getByTestId("tax-printing")).toHaveTextContent("GST · GSTIN 29ABCDE1234F1Z5");
    expect(screen.getByTestId("product-default-rate")).toHaveTextContent("12%");
    expect(screen.getByRole("link", { name: /edit in billing settings/i })).toHaveAttribute("href", "/billing/settings");
    expect(screen.getByRole("link", { name: /change in product settings/i })).toHaveAttribute("href", "/billing/products/settings");
  });

  it("offers only usable rates and explains the None fallback", async () => {
    renderPage();
    await screen.findByRole("option", { name: /GST 18%/ });
    expect(screen.queryByRole("option", { name: /Old rate/ })).toBeNull();
    expect(screen.getByText(/rate marked default on the Tax Rates page: Standard VAT/)).toBeInTheDocument();
    // live example uses the flagged default (20%) when None is selected
    expect(screen.getByTestId("tax-example")).toHaveTextContent("net 100.00, GST 20.00, total 120.00");
  });

  it("updates the example when a rate is chosen and saves only default_tax_rate_id", async () => {
    renderPage();
    await screen.findByRole("option", { name: /GST 18%/ });
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default Tax Rate"), { target: { value: "7" } });
    expect(screen.getByTestId("tax-example")).toHaveTextContent("total 118.00");
    expect(screen.getByText(/INR only/)).toBeInTheDocument();
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toEqual({ default_tax_rate_id: 7 });
  });

  it("choosing None saves null", async () => {
    m.get.mockResolvedValue({ ...SAVED, default_tax_rate_id: 7 });
    renderPage();
    await screen.findByRole("option", { name: /GST 18%/ });
    fireEvent.change(screen.getByLabelText("Default Tax Rate"), { target: { value: "" } });
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toEqual({ default_tax_rate_id: null });
  });

  it("a saved inactive rate is flagged and blocks Save until fixed", async () => {
    m.get.mockResolvedValue({ ...SAVED, default_tax_rate_id: 9 });
    renderPage();
    expect(await screen.findByText(/inactive or outside its effective dates/)).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Old rate.*not applied/ })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Default Tax Rate"), { target: { value: "8" } });
    expect(screen.queryByText(/inactive or outside its effective dates/)).toBeNull();
    expect(save()).not.toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default Tax Rate"), { target: { value: "9" } });
    expect(save()).toBeDisabled();
  });

  it("warns when automatic tax is off and shows inclusive pricing", async () => {
    m.get.mockResolvedValue({ ...SAVED, enable_auto_tax_calculation: false, tax_calculation_method: "inclusive", tax_rounding_method: "per_invoice" });
    renderPage();
    await screen.findByLabelText("Default Tax Rate");
    expect(screen.getByText(/Automatic tax is off/)).toBeInTheDocument();
    expect(screen.getByTestId("tax-method")).toHaveTextContent("Including tax");
    expect(screen.getByTestId("tax-example")).toHaveTextContent("net 83.33, GST 16.67, total 100.00");
    expect(screen.getByTestId("tax-rounding")).toHaveTextContent("invoice total");
  });

  it("a failed load shows an error with retry and no editable form", async () => {
    m.get.mockRejectedValue(new Error("Network down"));
    renderPage();
    expect(await screen.findByText(/Couldn't load tax settings/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Default Tax Rate")).toBeNull();
    expect(screen.queryByRole("button", { name: /save changes/i })).toBeNull();
  });

  it("Refresh with unsaved changes asks before discarding", async () => {
    renderPage();
    await screen.findByRole("option", { name: /GST 18%/ });
    fireEvent.change(screen.getByLabelText("Default Tax Rate"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(m.get).toHaveBeenCalledTimes(1);
  });
});

describe("tax settings helpers", () => {
  it("validates usable rates and computes examples", () => {
    expect(isUsableRate({ is_active: true, effective_to: "2000-01-01" }, "2026-12-04")).toBe(false);
    expect(isUsableRate({ is_active: true, effective_from: "2030-01-01" }, "2026-12-04")).toBe(false);
    expect(isUsableRate({ is_active: true }, "2026-12-04")).toBe(true);
    expect(validateTaxSettings({ default_tax_rate_id: "9" }, RATES).rate).toBeTruthy();
    expect(validateTaxSettings({ default_tax_rate_id: "" }, RATES)).toEqual({});
    expect(taxExample(10, false)).toEqual({ net: "100.00", tax: "10.00", total: "110.00" });
    expect(taxExample(25, true)).toEqual({ net: "80.00", tax: "20.00", total: "100.00" });
  });
});
