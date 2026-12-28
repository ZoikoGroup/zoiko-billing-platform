import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// Australia pilot: an Australian tax invoice uses the UK table with its own words (Tax Invoice, ABN, GST).

const m = vi.hoisted(() => ({ getView: vi.fn() }));
vi.mock("../service/billingService", () => ({ publicInvoiceApi: { getView: (...a) => m.getView(...a), createCheckout: vi.fn() } }));

import PublicInvoicePage from "./PublicInvoicePage";

const VIEW = {
  invoice_number: "AU-INV-1", status: "sent", currency: "AUD", subtotal: "100.00", tax_amount: "10.00", total_amount: "110.00",
  balance_due: "110.00", issue_date: "02 Dec 2026", display: { hide_tax_column: true, show_tax_breakdown: false, tax_label: "GST" },
  items: [{ line_number: 1, description: "SaaS", quantity: "1", unit_price: "100.00", tax_percentage: "10", tax_amount: "10.00",
    total_amount: "110.00", net_amount: "100.00", tax_rate_label: "10%" }],
  uk_vat_layout: false, seller_vat_number: null, tax_layout: "AU", tax_word: "GST", document_title: "Tax Invoice",
  seller_tax_number: "ABN 51 824 753 556", buyer_tax_lines: ["ABN 53 004 085 616"], total_excluding_tax: "100.00", tax_point: null,
  customer: { name: "Melbourne Buyer", gst_number: "53004085616" }, company: { name: "Wattle", billing_address: "Sydney" },
  payment: { payable: true, balance_due: "110.00", gateways: [], stripe: { configured: false, publishable_key: null, reason: null } },
};

afterEach(() => cleanup());

describe("Australian public invoice", () => {
  it("shows Tax Invoice, both ABNs and GST, and never VAT", async () => {
    m.getView.mockResolvedValue(VIEW);
    render(
      <MemoryRouter initialEntries={["/invoice/tokau"]}>
        <Routes><Route path="/invoice/:id" element={<PublicInvoicePage />} /></Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByTestId("seller-tax-number")).toHaveTextContent("ABN 51 824 753 556");
    expect(screen.getByText("Tax Invoice")).toBeInTheDocument();
    expect(screen.getByText("ABN 53 004 085 616")).toBeInTheDocument();
    const table = screen.getByRole("table");
    for (const h of ["GST rate", "Net amount", "GST"]) {
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    expect(screen.getByTestId("uk-total-excluding-vat")).toHaveTextContent("Total excluding GST");
    expect(document.body.textContent).not.toMatch(/VAT|Tax point/);
  });
});
