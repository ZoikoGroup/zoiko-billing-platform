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

  it("General tab shows the regional settings that work and hides the ones that do not", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await screen.findByDisplayValue("Acme");
    for (const label of ["Base Currency", "Default Currency", "Timezone", "Currency Precision", "Currency Symbol Position", "Date Format",
      "Fiscal Year Start", "Fiscal Year End"]) {
      expect(screen.getAllByRole("group", { name: label }).length).toBeGreaterThan(0);
    }
    for (const label of ["Home Currency", "Language", "Short Name"]) {         // home = base; language/short name do nothing yet
      expect(screen.queryByRole("group", { name: label })).toBeNull();
    }
  });

  it("saves Timezone, Default Currency, Fiscal Year End and Require Tax ID", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await screen.findByDisplayValue("Acme");
    const control = (label) => screen.getAllByLabelText(label).find((el) => ["SELECT", "INPUT"].includes(el.tagName));
    fireEvent.change(control("Timezone"), { target: { value: "Asia/Kolkata" } });
    fireEvent.change(control("Fiscal Year End"), { target: { value: "03-31" } });
    await openTab("Tax");
    fireEvent.click(screen.getByRole("switch", { name: "Require tax ID" }));
    fireEvent.click(screen.getAllByRole("button", { name: /save changes/i })[0]);
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalled());
    const sent = m.updateConfig.mock.calls.at(-1)[0];
    expect(sent).toMatchObject({ timezone: "Asia/Kolkata", fiscal_year_end: "03-31" });
    expect(sent.customer_extra_settings).toMatchObject({ require_tax_id_on_invoices: true });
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

  it("keeps JSON settings it didn't touch: penalty, interest and other customer settings round-trip", async () => {
    m.getConfig.mockResolvedValue({
      company_name: "Acme",
      penalty_settings: { type: "flat", value: 25, max_cap: 100 },
      interest_settings: { annual_rate: 12, compounding: "simple", waive_first_x_days: 5 },
      customer_extra_settings: { require_tax_id_on_invoices: false, auto_number_customers: true },
    });
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Tax");
    fireEvent.click(screen.getByRole("switch", { name: "Require tax ID" }));
    fireEvent.click(screen.getAllByRole("button", { name: /save changes/i })[0]);
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalled());
    const sent = m.updateConfig.mock.calls.at(-1)[0];
    expect(sent.customer_extra_settings).toEqual({ require_tax_id_on_invoices: true, auto_number_customers: true });
    expect(sent.penalty_settings).toEqual({ type: "flat", value: 25, max_cap: 100 });
    expect(sent.interest_settings).toEqual({ annual_rate: 12, compounding: "simple", waive_first_x_days: 5 });
  });

  it("Invoicing has one layout and one terms box that keep their paired settings in step", async () => {
    m.getConfig.mockResolvedValue({ company_name: "Acme", invoice_terms: "Pay in 30 days", invoice_terms_and_conditions: "" });
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Invoicing");
    expect(screen.queryByLabelText("PDF template")).toBeNull();
    expect(screen.queryByLabelText("Invoice terms")).toBeNull();
    expect(screen.getByLabelText("Terms and conditions")).toHaveValue("Pay in 30 days");   // the text the PDF prints today
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();            // showing it is not an edit
    fireEvent.change(screen.getByLabelText("Invoice template"), { target: { value: "compact" } });
    fireEvent.change(screen.getByLabelText("Terms and conditions"), { target: { value: "Net 15" } });
    fireEvent.click(screen.getAllByRole("button", { name: /save changes/i })[0]);
    await waitFor(() => expect(m.updateConfig).toHaveBeenCalled());
    expect(m.updateConfig.mock.calls.at(-1)[0]).toMatchObject({
      invoice_template: "compact", invoice_pdf_template: "compact",
      invoice_terms_and_conditions: "Net 15", invoice_terms: "Net 15",
    });
  });

  it("numbering is one row per document with labelled controls and a live example", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Invoicing");
    fireEvent.change(screen.getByLabelText("Credit note prefix"), { target: { value: "CR-" } });
    fireEvent.change(screen.getByLabelText("Credit note number format"), { target: { value: "PREFIX-{SEQ}" } });
    expect(screen.getByText("CR-00001")).toBeInTheDocument();                // same shape as the issued number
    for (const label of ["Invoice sequence reset", "Quote sequence reset", "Refund number format"]) {
      expect(screen.getByLabelText(label).tagName).toBe("SELECT");
    }
  });

  it("every tab explains what it is for, and the Collections tab labels the promise-to-pay grace correctly", async () => {
    render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
    await openTab("Collections");
    expect(screen.getByTestId("tab-intro")).toHaveTextContent(/unpaid/i);
    expect(screen.getByRole("group", { name: "Promise-to-Pay Grace" })).toHaveTextContent(/promised payment date/);
    expect(screen.getByRole("group", { name: "Grace Period" })).toHaveTextContent(/marked overdue/);
    expect(screen.queryByText(/Smart Organization Intelligence|Enterprise Billing Configuration/)).toBeNull();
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
