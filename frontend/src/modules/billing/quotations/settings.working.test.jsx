import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Quotation Settings: Default Currency and Version History are saved into the quotation settings blob (the
// billing configuration's own default currency is not touched from this page).

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
}));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import QuotationSettingsPage from "./settings";

beforeEach(() => { m.update.mockResolvedValue({}); });
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Quotation Settings: default currency and version history", () => {
  it("shows today's behaviour for an organization that never saved them", async () => {
    m.get.mockResolvedValue({ default_currency: "INR", quotation_extra_settings: {} });
    render(<MemoryRouter><QuotationSettingsPage /></MemoryRouter>);
    await screen.findByLabelText("Default quotation currency");
    expect(screen.getByLabelText("Default quotation currency")).toHaveValue("");          // customer's, else the organization's
    expect(screen.getByLabelText("Version history")).toHaveValue("false");
  });

  it("saves both, and never writes the organization's Default Currency", async () => {
    m.get.mockResolvedValue({ default_currency: "INR", quotation_extra_settings: { default_validity_days: 15 } });
    render(<MemoryRouter><QuotationSettingsPage /></MemoryRouter>);
    await screen.findByLabelText("Default quotation currency");
    fireEvent.change(screen.getByLabelText("Default quotation currency"), { target: { value: "EUR" } });
    fireEvent.change(screen.getByLabelText("Version history"), { target: { value: "true" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const sent = m.update.mock.calls[0][0];
    expect(sent.quotation_extra_settings).toMatchObject({ default_currency: "EUR", version_history: true, default_validity_days: 15 });
    expect(sent).not.toHaveProperty("default_currency");
  });

  it("loads saved values", async () => {
    m.get.mockResolvedValue({ quotation_extra_settings: { default_currency: "GBP", version_history: true } });
    render(<MemoryRouter><QuotationSettingsPage /></MemoryRouter>);
    await screen.findByLabelText("Default quotation currency");
    expect(screen.getByLabelText("Default quotation currency")).toHaveValue("GBP");
    expect(screen.getByLabelText("Version history")).toHaveValue("true");
  });
});
