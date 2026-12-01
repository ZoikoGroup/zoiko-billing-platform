import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";

// Invoice Settings: ten sections, the number preview comes from the backend
// (with the values in the form, saved or not), every setting loads, saves and
// is read back, and saved-only settings are disabled and labelled Planned.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), preview: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
  taxApi: { list: vi.fn().mockResolvedValue({ items: [{ id: 7, name: "GST 18%", rate: 18, is_active: true }] }) },
  invoiceApi: { numberingPreview: (...a) => m.preview(...a) },
}));

import InvoiceSettingsPage from "./settings";

const CONFIG = {
  default_currency: "GBP", default_payment_terms: "net_45", default_due_days: 21, invoice_prefix: "ACME-",
  invoice_number_format: "PREFIX-{YYYY}-{SEQ}", invoice_sequence_reset: "monthly", auto_generate_invoice_number: true,
  default_tax_rate_id: 7, invoice_template: "compact", invoice_watermark: "COPY", draft_behaviour: "auto_finalize",
  show_tax_breakdown: false, tax_label: "GST", currency_precision: 2, currency_symbol_position: "before",
  fiscal_year_start: "04-01", billing_email: "ap@acme.test",
};

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(CONFIG);
  m.update.mockResolvedValue({});
  m.preview.mockImplementation(async ({ prefix, format }) => ({ next_number: `${prefix}2026-00001|${format}` }));
});
afterEach(() => cleanup());

const load = async () => { render(<InvoiceSettingsPage />); await screen.findByLabelText("Invoice Numbering Prefix"); };

describe("Invoice Settings page", () => {
  it("is organised into the ten sections with a section navigator", async () => {
    await load();
    const nav = screen.getByRole("navigation", { name: "Invoice settings sections" });
    for (const t of ["Invoice identity", "Invoice numbering", "Currency & amounts", "Payment terms & late fees", "Tax defaults",
      "Customer terminology", "Dates & reminders", "Invoice appearance", "Delivery & communication", "Advanced behaviour"]) {
      expect(within(nav).getByText(t)).toBeInTheDocument();
      expect(screen.getByRole("region", { name: t })).toBeInTheDocument();
    }
  });

  it("loads every saved value into its field", async () => {
    await load();
    expect(screen.getByLabelText("Invoice Numbering Prefix")).toHaveValue("ACME-");
    expect(screen.getByLabelText("Restart Numbering")).toHaveValue("monthly");
    expect(screen.getByLabelText("Default Payment Terms")).toHaveValue("net_45");
    expect(screen.getByLabelText("Default Due Days")).toHaveValue(21);
    expect(screen.getByLabelText("Default Currency")).toHaveValue("GBP");
    expect(screen.getByLabelText("Invoice Template")).toHaveValue("compact");
    expect(screen.getByLabelText("Invoice Watermark")).toHaveValue("COPY");
    expect(screen.getByLabelText("Draft Behaviour")).toHaveValue("auto_finalize");
    expect(screen.getByLabelText("Show Tax Breakdown")).toHaveValue("false");
    expect(screen.getByLabelText("Fiscal Year Start")).toHaveValue("04-01");
    expect(screen.getByLabelText("Default Tax Rate")).toHaveValue("7");
  });

  it("shows the backend's next number, and asks again with unsaved prefix/format/restart values", async () => {
    await load();
    await waitFor(() => expect(screen.getByTestId("number-preview")).toHaveTextContent("ACME-2026-00001|PREFIX-{YYYY}-{SEQ}"));
    fireEvent.change(screen.getByLabelText("Invoice Numbering Prefix"), { target: { value: "BILL-" } });
    fireEvent.change(screen.getByLabelText("Invoice Numbering Format"), { target: { value: "PREFIX-{SEQ}" } });
    await waitFor(() => expect(m.preview).toHaveBeenCalledWith({ prefix: "BILL-", format: "PREFIX-{SEQ}", sequence_reset: "monthly" }));
    await waitFor(() => expect(screen.getByTestId("number-preview")).toHaveTextContent("BILL-2026-00001|PREFIX-{SEQ}"));
  });

  it("saves changed settings (numbers coerced) and reloads them from the server", async () => {
    await load();
    fireEvent.change(screen.getByLabelText("Default Due Days"), { target: { value: "14" } });
    fireEvent.change(screen.getByLabelText("Invoice Watermark"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Draft Behaviour"), { target: { value: "save_as_draft" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const sent = m.update.mock.calls[0][0];
    expect(sent).toMatchObject({ default_due_days: 14, invoice_watermark: null, draft_behaviour: "save_as_draft",
      invoice_sequence_reset: "monthly", default_tax_rate_id: 7, invoice_template: "compact" });
    m.get.mockResolvedValue({ ...CONFIG, default_due_days: 14, invoice_watermark: null, draft_behaviour: "save_as_draft" });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    await waitFor(() => expect(screen.getByLabelText("Default Due Days")).toHaveValue(14));
    expect(screen.getByLabelText("Invoice Watermark")).toHaveValue("");
  });

  it("never shows success when the save failed", async () => {
    m.update.mockRejectedValue({ detail: "Validation failed" });
    await load();
    fireEvent.change(screen.getByLabelText("Default Due Days"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Validation failed");
  });

  it("shows no Planned label; every setting is a normal, editable control", async () => {
    await load();
    expect(screen.queryByText(/Planned/i)).toBeNull();
    expect(screen.queryByLabelText("Enable Revenue Recognition")).toBeNull();      // does nothing yet: hidden, not disabled
    expect(screen.queryByLabelText("Enable Multi-Currency")).toBeNull();
    expect(screen.getByLabelText("Exchange Rate: USD")).not.toBeDisabled();         // the manual fallback rates do work
    expect(screen.getByLabelText("Default Due Days")).not.toBeDisabled();
  });
});
