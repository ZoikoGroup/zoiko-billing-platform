import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Customer Settings layout: three sections, credit days explained against
// the payment terms, and invalid numbers block Save.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a), getConfig: () => Promise.resolve({}) }, invalidateConfigCache: () => {} }));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));

import CustomerSettingsPage from "./settings";

beforeEach(() => { vi.clearAllMocks(); m.get.mockResolvedValue({ default_payment_terms: "net_45", base_currency: "USD" }); m.update.mockResolvedValue({}); });
afterEach(() => cleanup());

describe("Customer Settings layout", () => {
  it("groups the settings into three sections", async () => {
    render(<MemoryRouter><CustomerSettingsPage /></MemoryRouter>);
    await screen.findByLabelText("Default payment terms");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent))
      .toEqual(["New customer defaults", "Customer numbering", "Required details and credit control"]);
  });

  it("explains that empty credit days follow the payment terms", async () => {
    render(<MemoryRouter><CustomerSettingsPage /></MemoryRouter>);
    const days = await screen.findByLabelText("Default credit days");
    expect(days).toHaveAttribute("placeholder", "45 (from payment terms)");
    fireEvent.change(screen.getByLabelText("Default payment terms"), { target: { value: "net_15" } });
    expect(screen.getByLabelText("Default credit days")).toHaveAttribute("placeholder", "15 (from payment terms)");
  });

  it("negative credit limit or out-of-range credit days block Save", async () => {
    render(<MemoryRouter><CustomerSettingsPage /></MemoryRouter>);
    fireEvent.change(await screen.findByLabelText("Default credit limit"), { target: { value: "-5" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/positive amount/);
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default credit limit"), { target: { value: "1000" } });
    fireEvent.change(screen.getByLabelText("Default credit days"), { target: { value: "400" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 365/);
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default credit days"), { target: { value: "20" } });
    expect(screen.getByRole("button", { name: /save changes/i })).toBeEnabled();
  });
});
