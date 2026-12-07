import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Product Settings: one page (no tabs), only settings the server applies,
// the tax rate entered as a percentage, and invalid values block Save.

const m = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { getConfig: (...a) => m.getConfig(...a), updateConfig: (...a) => m.updateConfig(...a) },
  productApi: { listCategories: () => Promise.resolve([{ id: 3, name: "Hardware" }]), listUsageBillable: () => Promise.resolve([]) },
}));
vi.mock("../../../service/billingConfigCache", () => ({ invalidateGlobalBillingConfig: vi.fn(), subscribeBillingConfigInvalidation: vi.fn() }));

import ProductSettingsPage, { validateProductSettings, renderProductCode } from "./settings";

const SAVED = { product_numbering_prefix: "PROD-", product_numbering_format: "{PREFIX}{NUMBER}", default_currency: "USD", usage_billing_unit: "unit", require_sku: "no", max_discount_percentage: 20 };
beforeEach(() => { vi.clearAllMocks(); m.getConfig.mockResolvedValue(SAVED); m.updateConfig.mockResolvedValue({}); });
afterEach(() => cleanup());
const renderPage = () => render(<MemoryRouter><ProductSettingsPage /></MemoryRouter>);
const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Product Settings", () => {
  it("is one page with two sections and no unenforced discount cap or meter list", async () => {
    renderPage();
    await screen.findByLabelText("Product numbering prefix");
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Product codes", "New product defaults"]);
    expect(screen.queryByText(/discount/i)).toBeNull();
    expect(screen.queryByText(/Configured Meters/i)).toBeNull();
    // 5-digit number, as the server renders it: in the Format row's preview and
    // again in the "Next code" summary card at the top.
    expect(screen.getAllByText("PROD-00001")).toHaveLength(2);
  });

  it("requiring a code disables the numbering fields and explains why", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("switch", { name: /require sku/i }));
    expect(screen.getByLabelText("Product numbering prefix")).toBeDisabled();
    expect(screen.getByText(/The numbering below isn't used/)).toBeInTheDocument();
  });

  it("the tax rate is a percentage; a fraction like 0.18 gets a one-click fix", async () => {
    renderPage();
    const tax = await screen.findByLabelText("Default tax rate");
    fireEvent.change(tax, { target: { value: "0.18" } });
    expect(screen.getByText(/This means 0.18%/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fix it" }));
    expect(screen.getByLabelText("Default tax rate")).toHaveValue(18);
    fireEvent.click(save());
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalledTimes(1));
    const payload = m.updateConfig.mock.calls[0][0];
    expect(payload.default_tax_rate).toBe("18");
    expect(payload).not.toHaveProperty("max_discount_percentage");            // never sent: left as stored
  });

  it("a custom pattern without {NUMBER} blocks Save", async () => {
    renderPage();
    fireEvent.change(await screen.findByLabelText("Product numbering format"), { target: { value: "custom" } });
    fireEvent.change(screen.getByLabelText("Custom numbering pattern"), { target: { value: "{PREFIX}" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/must include \{NUMBER\}/);
    expect(save()).toBeDisabled();
  });
});

describe("helpers", () => {
  it("validate and preview", () => {
    expect(validateProductSettings({ product_numbering_prefix: "A B", product_numbering_format: "{NUMBER}", default_tax_rate: "120" })).toMatchObject({ prefix: expect.any(String), tax: expect.any(String) });
    expect(validateProductSettings({ product_numbering_prefix: "SKU-", product_numbering_format: "{PREFIX}{NUMBER}", default_tax_rate: "" })).toEqual({});
    expect(renderProductCode("{NUMBER}", "X-")).toBe("00001");
  });
});
