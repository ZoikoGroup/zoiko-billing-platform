import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Billing Configuration: every previously available field is present (none hidden),
// no "Planned" badge exists, and the payment methods shown to customers save supported_payment_methods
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

  // The settings rule: a setting is shown only if it works. Anything that does
  // nothing yet is hidden and listed as roadmap in docs/BILLING_CONFIGURATION_AUDIT.
  it("Advanced tab shows only switches that change behaviour", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Advanced");
    expect(document.getElementById("enable_quotes")).not.toBeNull();
    for (const id of ["enable_approval_workflow", "enable_audit_logs", "enable_auto_taxes"]) {
      expect(document.getElementById(id)).toBeNull();
    }
    expect(screen.queryByText(/Planned|not available yet|not applied/i)).toBeNull();
  });

  it("General tab keeps the regional settings that work and hides the ones that do not", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await screen.findByDisplayValue("Acme");
    for (const label of ["Base Currency", "Currency Precision", "Currency Symbol Position", "Date Format", "Fiscal Year Start"]) {
      expect(screen.getAllByRole("group", { name: label }).length).toBeGreaterThan(0);
    }
    for (const label of ["Default Currency", "Home Currency", "Fiscal Year End", "Timezone", "Language", "Short Name"]) {
      expect(screen.queryByRole("group", { name: label })).toBeNull();
    }
  });

  it("has no Revenue tab, and no revenue-recognition, multi-currency, SMS, WhatsApp or auto-capture switches", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await screen.findByDisplayValue("Acme");
    expect(screen.queryByRole("tab", { name: /revenue/i })).toBeNull();
    for (const id of ["enable_revenue_recognition", "enable_multi_currency", "reminder_sms_enabled",
      "reminder_whatsapp_enabled", "auto_capture_enabled", "withholding_tax_enabled", "reverse_charge_enabled", "compound_tax_enabled"]) {
      expect(document.getElementById(id)).toBeNull();
    }
  });

  it("the Tax tab keeps the applied tax types and settings", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Tax");
    for (const id of ["gst_enabled", "sales_tax_enabled", "service_tax_enabled", "is_tax_inclusive_default", "show_tax_on_invoice", "enable_auto_tax_calculation"]) {
      expect(document.getElementById(id)).not.toBeNull();
      expect(document.getElementById(id)).not.toBeDisabled();
    }
  });
});
