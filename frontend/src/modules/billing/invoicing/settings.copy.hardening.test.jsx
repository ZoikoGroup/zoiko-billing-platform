import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// Production audit: Invoice Settings read "Automatically send invoices to
// undefined when finalized" — the page destructured a `pluralLower` field the
// terminology hook doesn't return.
// Rebuild (Dec 2026): Auto-Send Receipts moved off this page (it is a payment
// setting, edited in Billing settings), so only the invoice copy is checked.

vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: vi.fn().mockResolvedValue({ default_currency: "USD", auto_send_invoices: false }), update: vi.fn(), getConfig: () => Promise.resolve({}) },
  taxApi: { list: vi.fn().mockResolvedValue([]) },
  invoiceApi: { numberingPreview: vi.fn().mockResolvedValue({ next_number: "INV-2026-00001" }) },
  invalidateConfigCache: () => {},
}));

import InvoiceSettingsPage from "./settings";

beforeEach(() => vi.clearAllMocks());

describe("Invoice Settings copy", () => {
  it("auto-send description names the customer term, never 'undefined'", async () => {
    render(<InvoiceSettingsPage />);
    expect(await screen.findByText(/Automatically send invoices to customers when finalized/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\bundefined\b/);
  });
});
