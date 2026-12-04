import { describe, it, expect, vi, afterEach, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Payment Settings: every field shown works. Dunning, escalation and partial payments are the billing
// configuration's own columns, edited in Billing settings and shown read-only here; everything editable
// lives in the payment settings blob.
// Fields nothing reads are not on the page at all (no "Planned" labels).

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
  taxApi: { list: () => Promise.resolve({ items: [{ id: 7, name: "GST 18%", rate: 18, is_active: true }] }) },
}));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import PaymentSettingsPage from "./settings";
import TaxSettingsPage from "../tax/settings";

beforeEach(() => { m.update.mockResolvedValue({}); });
afterEach(() => { cleanup(); vi.clearAllMocks(); });
const field = (label) => screen.getByLabelText(label);

describe("Payments Settings", () => {
  // Rebuilt page: "Enable Partial Payments" and the five dunning/escalation
  // fields are edited in Billing settings (/billing/settings), so they are now
  // read-only here with a link (one editor per value) and are no longer sent on
  // save. Booleans are switches (aria-checked) instead of Enabled/Disabled selects.
  it("shows only working settings, with the defaults the server applies", async () => {
    m.get.mockResolvedValue({ default_currency: "USD", payment_extra_settings: {} });
    render(<MemoryRouter><PaymentSettingsPage /></MemoryRouter>);
    expect(await screen.findByLabelText("Payment Numbering Prefix")).toBeInTheDocument();

    for (const label of ["Auto-Generate Payment Numbers", "Partial Payment Min %", "Refund Policy", "Enable Receipts",
      "Receipt Email Subject", "Enable collections", "Auto-assign cases", "Default collection priority", "Auto-refund on cancel", "Payment notes"]) {
      expect(field(label)).toBeEnabled();
    }
    // Nothing reads these: not on the page, not labelled "Planned".
    for (const label of ["Default Payment Gateway", "Auto-Reconcile Payments", "Require Credit Card", "Payment Terms (Days)", "Payment Currency"]) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    // Edited in Billing settings: shown, not editable here.
    for (const label of ["Enable Partial Payments", "Enable dunning", "Max dunning attempts", "Dunning interval", "Escalation days"]) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    expect(screen.queryByText(/Planned/i)).toBeNull();
    // Never-saved orgs show what the server does today.
    expect(field("Refund Policy")).toHaveValue("anytime");
    expect(field("Partial Payment Min %")).toHaveValue(0);
    expect(field("Automatic dunning")).toHaveTextContent("Off");
    expect(field("Enable collections")).toHaveAttribute("aria-checked", "true");
    expect(field("Auto-assign cases")).toHaveAttribute("aria-checked", "false");
    expect(field("Auto-refund on cancel")).toHaveAttribute("aria-checked", "false");
  });

  it("loads the saved values and saves only the payment settings blob", async () => {
    m.get.mockResolvedValue({
      auto_dunning: true, dunning_level_count: 3, dunning_wait_days: 5, enable_escalation_to_collections: true, collections_wait_days: 21,
      payment_extra_settings: { enable_collections: false, collections_auto_assign: true, default_collection_priority: "urgent",
        auto_refund_on_cancel: true, payment_notes: "Bank: IBAN 123" },
    });
    render(<MemoryRouter><PaymentSettingsPage /></MemoryRouter>);
    await screen.findByLabelText("Payment Numbering Prefix");
    expect(field("Automatic dunning")).toHaveTextContent("On");
    expect(field("Reminder levels")).toHaveTextContent("3 levels");
    expect(field("Start reminders after")).toHaveTextContent("5 days overdue");
    expect(field("Escalate to collections")).toHaveTextContent("After 21 days overdue");
    expect(field("Enable collections")).toHaveAttribute("aria-checked", "false");
    expect(field("Default collection priority")).toHaveValue("urgent");
    expect(field("Payment notes")).toHaveValue("Bank: IBAN 123");

    fireEvent.change(field("Default collection priority"), { target: { value: "" } });
    fireEvent.change(field("Payment notes"), { target: { value: "Pay within 7 days" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const sent = m.update.mock.calls[0][0];
    expect(Object.keys(sent)).toEqual(["payment_extra_settings"]);
    expect(sent.payment_extra_settings).toMatchObject({ enable_collections: false, collections_auto_assign: true,
      default_collection_priority: null, auto_refund_on_cancel: true, payment_notes: "Pay within 7 days" });
    // none of the removed copies are written back
    for (const gone of ["enable_dunning", "dunning_max_attempts", "payment_terms_days", "default_payment_gateway", "auto_reconcile", "auto_dunning"]) {
      expect(sent.payment_extra_settings).not.toHaveProperty(gone);
    }
  });
});

describe("Tax Settings", () => {
  it("only the default tax rate remains; the copies of Tax-tab settings are gone", async () => {
    m.get.mockResolvedValue({});
    render(<MemoryRouter><TaxSettingsPage /></MemoryRouter>);
    expect(await screen.findByText("Default Tax Rate")).toBeInTheDocument();
    expect(screen.queryByText(/Planned/i)).toBeNull();
    for (const label of ["Auto Calculation", "Tax on Shipping", "Tax Inclusive Pricing", "Tax Rounding Method", "Tax Number / VAT ID"]) {
      expect(screen.queryByLabelText(label)).toBeNull();
      expect(screen.queryByText(label)).toBeNull();
    }
  });

  it("saves only the default tax rate, so it can never write the duplicates back", async () => {
    m.get.mockResolvedValue({ default_tax_rate_id: null });
    render(<MemoryRouter><TaxSettingsPage /></MemoryRouter>);
    await screen.findByText("Default Tax Rate");
    await screen.findByRole("option", { name: /GST 18%/ });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toEqual({ default_tax_rate_id: 7 });
  });
});
