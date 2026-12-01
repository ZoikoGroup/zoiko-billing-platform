import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Billing Configuration: settings nothing applies are disabled "Planned",
// and the payment methods shown to customers save supported_payment_methods
// (the list the public invoice page reads).

const m = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: {
    getConfig: (...a) => m.getConfig(...a), updateConfig: (...a) => m.updateConfig(...a),
    getExchangeRates: () => Promise.resolve(null), refreshExchangeRates: () => Promise.resolve(null),
    validateConfig: () => Promise.resolve({}), getHealth: () => Promise.resolve({}),
    listEmailTemplates: () => Promise.resolve([]), getNumberingDiagnostics: () => Promise.resolve({}),
    getTaxDiagnostics: () => Promise.resolve({}), getExchangeRateDiagnostics: () => Promise.resolve({}),
    testSmtp: () => Promise.resolve({}), previewEmailTemplate: () => Promise.resolve({}), validateFull: () => Promise.resolve({}),
  },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));
if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = HTMLElement.prototype.scrollIntoView || function noop() {};
  HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
}

import BillingSettingsPage from "./settings";

beforeEach(() => {
  vi.clearAllMocks();
  m.getConfig.mockResolvedValue({ company_name: "Acme", supported_payment_methods: ["credit_card", "bank_transfer"] });
  m.updateConfig.mockResolvedValue({});
});
afterEach(() => cleanup());

const openTab = async (name) => {
  await screen.findByDisplayValue("Acme");
  fireEvent.click(screen.getByRole("tab", { name: new RegExp(name, "i") }));
};

describe("Billing Configuration audit", () => {
  it("offers payment methods from supported_payment_methods and saves the list", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Payments");
    expect(screen.queryByRole("switch", { name: "PayPal" })).toBeNull();
    expect(screen.queryByRole("switch", { name: "Razorpay" })).toBeNull();
    expect(screen.getByRole("switch", { name: "Bank Transfer" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("switch", { name: "UPI" }));
    fireEvent.click(screen.getAllByRole("button", { name: /save changes/i })[0]);
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalled());
    expect(m.updateConfig.mock.calls[0][0].supported_payment_methods).toEqual(["credit_card", "bank_transfer", "upi"]);
  });

  it("has no Planned labels and no switch that does nothing", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Advanced");
    expect(document.getElementById("enable_approval_workflow")).toBeNull();     // removed: no approval module
    expect(document.getElementById("enable_audit_logs")).toBeNull();
    expect(document.getElementById("enable_quotes")).not.toBeDisabled();
    expect(screen.queryByText(/Planned/i)).toBeNull();
  });
});
