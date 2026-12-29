import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

// Invoice Settings layout: grouped sections in one column, only settings the
// server applies, organization-wide values read-only with a link, inline
// validation that blocks Save, and a payload holding only this page's fields.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), preview: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a), getConfig: () => Promise.resolve({}) },
  taxApi: { list: vi.fn().mockResolvedValue([{ id: 7, name: "VAT", rate: 20, is_active: true }]) },
  invoiceApi: { numberingPreview: (...a) => m.preview(...a) },
  invalidateConfigCache: () => {},
}));

import InvoiceSettingsPage, { validateInvoiceSettings, toForm, toPayload, lateFeeExample } from "./settings";

const SAVED = {
  invoice_prefix: "INV-", invoice_number_format: "PREFIX-{YYYY}-{SEQ}", invoice_sequence_reset: "annually",
  auto_generate_invoice_number: true, default_payment_terms: "net_30", default_due_days: 30, payment_reminder_days_before: 3,
  late_payment_fee_percentage: "0.00", late_payment_fee_flat: "0.00", default_tax_rate_id: null,
  invoice_template: "standard", invoice_logo_url: null, invoice_watermark: null, show_tax_breakdown: true, show_discount: true,
  show_shipping: true, invoice_terms_and_conditions: null, draft_behaviour: "save_as_draft", auto_send_invoices: false,
  enable_auto_apply_credits: false, relationship_terminology: "customer",
  // Not edited here: must never be sent back.
  default_currency: "EUR", fiscal_year_start: "04-01", logo_url: "https://org.test/logo.png", billing_email: "billing@org.test",
  auto_dunning: true, dunning_level_count: 4, auto_send_receipts: true, exchange_rate_usd: "1.08", quote_prefix: "QTE-",
};

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(SAVED);
  m.update.mockResolvedValue({});
  m.preview.mockResolvedValue({ next_number: "INV-2026-00042" });
});
afterEach(() => cleanup());

const load = async () => { render(<InvoiceSettingsPage />); await screen.findByLabelText("Invoice Numbering Prefix"); };
const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Invoice Settings layout", () => {
  it("shows the grouped sections in order, with an intro banner", async () => {
    await load();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Invoice numbering", "Due dates, reminders and late fees", "Tax on new invoices", "Invoice appearance",
      "Issuing and sending", "Customer terminology", "Set on other pages",
    ]);
    expect(screen.getByText(/apply to invoices created or issued/)).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Invoice settings sections" })).toBeNull();
  });

  it("shows organization-wide values read-only with links to where they are edited", async () => {
    await load();
    expect(screen.getByText("EUR · 2 decimals")).toBeInTheDocument();
    expect(screen.getByText("billing@org.test")).toBeInTheDocument();
    const links = screen.getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(links).toEqual(expect.arrayContaining(["/billing/settings", "/billing/payments/settings", "/billing/dunning/levels"]));
    // The org logo is the fallback for an empty invoice logo.
    expect(screen.getByAltText("Invoice logo preview")).toHaveAttribute("src", "https://org.test/logo.png");
  });

  it("shows live examples: next number, late fee and reminder", async () => {
    await load();
    await waitFor(() => expect(screen.getByTestId("number-preview")).toHaveTextContent("INV-2026-00042"));
    expect(screen.getByTestId("late-fee-example")).toHaveTextContent("No late fee is charged.");
    fireEvent.change(screen.getByLabelText("Late Payment Fee (%)"), { target: { value: "1.5" } });
    fireEvent.change(screen.getByLabelText("Late Payment Flat Fee"), { target: { value: "10" } });
    expect(screen.getByTestId("late-fee-example")).toHaveTextContent("25.00");
    fireEvent.change(screen.getByLabelText("Payment Reminder Days Before Due"), { target: { value: "0" } });
    expect(screen.getByText("No reminder is sent.")).toBeInTheDocument();
  });

  it("a flat late fee belongs to one currency: the page says which, and what the others get (item 101)", async () => {
    m.get.mockResolvedValue({ ...SAVED, late_payment_fee_flat: "500.00", late_payment_fee_percentage: "2.00", late_payment_fee_currency: "INR" });
    await load();
    expect(screen.getByText(/The flat amount is in INR and is added only to INR invoices; invoices in any other currency get only the percentage/)).toBeInTheDocument();
    expect(screen.queryByText(/same number in its own currency/)).not.toBeInTheDocument();
    expect(screen.getByTestId("late-fee-example")).toHaveTextContent("520.00");
    expect(screen.getByTestId("late-fee-example")).toHaveTextContent("The same balance in another currency → 20.00");
    fireEvent.change(screen.getByLabelText("Late Payment Flat Fee"), { target: { value: "10" } });      // a new amount: the organization's currency
    expect(screen.getByText(/The flat amount is in EUR/)).toBeInTheDocument();
  });

  it("invalid values show an inline error and disable Save", async () => {
    await load();
    fireEvent.change(screen.getByLabelText("Invoice Numbering Prefix"), { target: { value: "IN V" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/letters, numbers, hyphens/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Invoice Numbering Prefix"), { target: { value: "INV-" } });
    fireEvent.change(screen.getByLabelText("Default Due Days"), { target: { value: "400" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 365/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default Due Days"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Invoice Logo URL"), { target: { value: "logo.png" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/https:\/\//);
    expect(save()).toBeDisabled();
  });

  it("saves only this page's settings, with blanks converted for the server", async () => {
    await load();
    fireEvent.click(screen.getByRole("switch", { name: "Auto-Send Invoices" }));
    fireEvent.click(screen.getByRole("switch", { name: "Show Shipping" }));
    fireEvent.change(screen.getByLabelText("Late Payment Fee (%)"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Invoice Logo URL"), { target: { value: "https://cdn.test/inv.png" } });
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const p = m.update.mock.calls[0][0];
    expect(p).toMatchObject({
      auto_send_invoices: true, show_shipping: false, late_payment_fee_percentage: "2", late_payment_fee_flat: "0",
      invoice_logo_url: "https://cdn.test/inv.png", invoice_watermark: null,
      invoice_terms_and_conditions: null, default_due_days: 30, payment_reminder_days_before: 3,
    });
    for (const k of ["default_currency", "fiscal_year_start", "logo_url", "billing_email", "auto_dunning", "dunning_level_count",
      "auto_send_receipts", "exchange_rate_usd", "quote_prefix"]) {
      expect(p).not.toHaveProperty(k);
    }
  });

  it("Refresh with unsaved changes asks before discarding them", async () => {
    await load();
    fireEvent.change(screen.getByLabelText("Default Due Days"), { target: { value: "15" } });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    expect(screen.getByText("Discard unsaved changes?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /discard & refresh/i }));
    await waitFor(() => expect(screen.getByLabelText("Default Due Days")).toHaveValue(30));
    expect(m.get).toHaveBeenCalledTimes(2);
  });
});

describe("helpers", () => {
  it("validate, map and compute examples", () => {
    const ok = toForm(SAVED);
    expect(ok.late_payment_fee_percentage).toBe("");                      // "0.00" = no fee
    expect(validateInvoiceSettings(ok)).toEqual({});
    expect(validateInvoiceSettings({ ...ok, invoice_prefix: "" })).toHaveProperty("prefix");
    expect(validateInvoiceSettings({ ...ok, invoice_prefix: "ABCDEFGHIJK" })).toHaveProperty("prefix");
    expect(validateInvoiceSettings({ ...ok, payment_reminder_days_before: "91" })).toHaveProperty("reminder");
    expect(validateInvoiceSettings({ ...ok, late_payment_fee_percentage: "101" })).toHaveProperty("feePct");
    expect(validateInvoiceSettings({ ...ok, late_payment_fee_flat: "-1" })).toHaveProperty("feeFlat");
    expect(validateInvoiceSettings({ ...ok, invoice_watermark: "x".repeat(41) })).toHaveProperty("watermark");
    expect(toPayload({ ...ok, default_tax_rate_id: "7" }).default_tax_rate_id).toBeUndefined();   // owned by Tax settings
    expect(lateFeeExample("1.5", "10")).toBe("25.00");
  });
});
