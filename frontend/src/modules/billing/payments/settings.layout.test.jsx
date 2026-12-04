import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";

// Payment Settings layout: grouped sections, shared values read-only with a
// link to Billing settings, a live number preview, invalid values block Save,
// and Save sends only the payment settings blob.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) } }));

import PaymentSettingsPage, { renderPaymentNumber, validatePaymentSettings } from "./settings";

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue({ enable_partial_payments: true, auto_send_receipts: true, payment_extra_settings: { _settings_version: 2 } });
  m.update.mockResolvedValue({});
});
afterEach(() => cleanup());

const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Payment Settings layout", () => {
  it("groups the settings into sections", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Payment numbering", "Partial payments", "Refunds", "Receipts", "Dunning and escalation", "Collections cases", "Online card payments",
    ]);
    expect(screen.getByRole("link", { name: /open stripe connect/i })).toHaveAttribute("href", "/billing/payments/stripe-connect");
    expect(screen.getAllByRole("link", { name: /change in billing settings/i }).length).toBeGreaterThan(0);
  });

  it("previews the next payment number and falls back to the defaults when blank", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    expect(screen.getByTestId("payment-number-preview")).toHaveTextContent("PAY-00001");
    fireEvent.change(screen.getByLabelText("Payment Numbering Prefix"), { target: { value: "RCPT-" } });
    expect(screen.getByTestId("payment-number-preview")).toHaveTextContent("RCPT-00001");
    expect(renderPaymentNumber("{NUMBER}/{PREFIX}", "R")).toBe("00001/R");
  });

  it("turning off automatic numbering disables the pattern fields", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    fireEvent.click(screen.getByRole("switch", { name: "Auto-Generate Payment Numbers" }));
    expect(screen.getByLabelText("Payment Numbering Prefix")).toBeDisabled();
    expect(screen.getByLabelText("Payment Numbering Format")).toBeDisabled();
  });

  it("invalid values show an error and block Save", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    fireEvent.change(screen.getByLabelText("Payment Numbering Format"), { target: { value: "{PREFIX}" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/must include \{NUMBER\}/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Payment Numbering Format"), { target: { value: "{PREFIX}{NUMBER}" } });
    fireEvent.change(screen.getByLabelText("Partial Payment Min %"), { target: { value: "150" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 99/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Partial Payment Min %"), { target: { value: "25" } });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("250.00")).toBeInTheDocument();     // live example on a 1,000.00 invoice
    expect(save()).toBeEnabled();
    expect(validatePaymentSettings({ auto_generate_payment_number: true, default_payment_prefix: "A B", payment_number_format: "",
      partial_payment_min_percent: "0", receipt_email_subject: "", payment_notes: "" })).toHaveProperty("prefix");
  });

  it("saves only the payment settings blob, with typed values", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    fireEvent.change(screen.getByLabelText("Payment Numbering Prefix"), { target: { value: " RCPT- " } });
    fireEvent.change(screen.getByLabelText("Partial Payment Min %"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Refund Policy"), { target: { value: "within_30_days" } });
    fireEvent.click(screen.getByRole("switch", { name: "Enable Receipts" }));
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    expect(m.update.mock.calls[0][0]).toEqual({
      payment_extra_settings: {
        auto_generate_payment_number: true, default_payment_prefix: "RCPT-", payment_number_format: "",
        partial_payment_min_percent: 10, refund_policy: "within_30_days", auto_refund_on_cancel: false,
        enable_receipts: false, receipt_email_subject: "", payment_notes: "",
        enable_collections: true, collections_auto_assign: false, default_collection_priority: null,
      },
    });
  });

  it("warns that receipts are off organization-wide", async () => {
    m.get.mockResolvedValue({ auto_send_receipts: false, payment_extra_settings: {} });
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    expect(screen.getByLabelText("Automatic receipts")).toHaveTextContent("Off");
    expect(screen.getByText(/switched off in Billing settings/)).toBeInTheDocument();
  });

  it("asks before Refresh discards unsaved edits", async () => {
    render(<PaymentSettingsPage />);
    await screen.findByLabelText("Payment Numbering Prefix");
    fireEvent.change(screen.getByLabelText("Payment notes"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    expect(screen.getByRole("dialog", { name: /discard unsaved changes/i })).toBeInTheDocument();
    expect(m.get).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /discard & refresh/i }));
    await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
  });
});
