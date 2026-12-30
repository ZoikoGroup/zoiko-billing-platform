import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, within } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// UK Part A: a UK VAT invoice shows the tax point, the seller's VAT number, each line's VAT rate and net amount,
// and Total excluding VAT, even when the display switches would hide tax. Every other invoice is unchanged.

const m = vi.hoisted(() => ({ getView: vi.fn(), createCheckout: vi.fn() }));
vi.mock("../service/billingService", () => ({
  publicInvoiceApi: { getView: (...a) => m.getView(...a), createCheckout: (...a) => m.createCheckout(...a) },
}));

import PublicInvoicePage from "./PublicInvoicePage";

const view = (uk) => ({
  invoice_number: "UK-INV-1", status: "sent", currency: "GBP",
  subtotal: "130.00", tax_amount: "20.00", total_amount: "150.00", balance_due: "150.00",
  issue_date: "01 Jun 2026",
  display: { hide_tax_column: true, show_tax_breakdown: false, tax_label: "VAT" },
  seller_registration: "VAT Registration Number: GB987654321",
  items: [
    { line_number: 1, description: "Support", quantity: "1", unit_price: "100.00", tax_percentage: "20",
      tax_amount: "20.00", total_amount: "120.00",
      ...(uk ? { net_amount: "100.00", tax_rate_label: "20%" } : { net_amount: null, tax_rate_label: null }) },
    { line_number: 2, description: "Books", quantity: "1", unit_price: "30.00", tax_percentage: "0",
      tax_amount: "0.00", total_amount: "30.00",
      ...(uk ? { net_amount: "30.00", tax_rate_label: "0% (zero-rated)" } : { net_amount: null, tax_rate_label: null }) },
  ],
  uk_vat_layout: uk,
  tax_point: uk ? "28 May 2026" : null,
  total_excluding_tax: uk ? "130.00" : null,
  seller_vat_number: uk ? "GB987654321" : null,
  company: { name: "Albion Cloud", billing_address: "London" },
  payment: { payable: true, balance_due: "150.00", gateways: [], stripe: { configured: false, publishable_key: null, reason: null } },
});

const renderPage = () => render(
  <MemoryRouter initialEntries={["/invoice/tokuk"]}>
    <Routes><Route path="/invoice/:id" element={<PublicInvoicePage />} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("the seller's logo (items 312 and 330)", () => {
  it("shows when the seller has one, hides when it cannot load, and is absent without one", async () => {
    const v = view(false);
    m.getView.mockResolvedValue({ ...v, company: { ...v.company, logo_url: "https://api.example.com/api/v1/public/logos/x" } });
    renderPage();
    const logo = await screen.findByRole("img", { name: "Albion Cloud logo" });
    expect(logo).toHaveAttribute("src", "https://api.example.com/api/v1/public/logos/x");
    fireEvent.error(logo);
    expect(logo).not.toBeVisible();
    cleanup();
    m.getView.mockResolvedValue(v);
    renderPage();
    await screen.findByText("Albion Cloud", { selector: ".pub-billing-name" });
    expect(screen.queryByTestId("seller-logo")).toBeNull();
  });
});

describe("UK Part A public invoice", () => {
  it("uk_vat_layout true: shows tax point, VAT number, rate, net and total excluding VAT despite hide switches", async () => {
    m.getView.mockResolvedValue(view(true));
    renderPage();
    expect(await screen.findByText("Tax point (time of supply)")).toBeInTheDocument();
    expect(screen.getByText("28 May 2026")).toBeInTheDocument();
    expect(screen.getByTestId("seller-vat-number")).toHaveTextContent("VAT No. GB987654321");
    expect(screen.queryByTestId("seller-registration")).toBeNull();

    const table = screen.getByRole("table");
    for (const h of ["VAT rate", "Net amount", "VAT"]) {
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    expect(within(table).getByText("20%")).toBeInTheDocument();
    expect(within(table).getByText("0% (zero-rated)")).toBeInTheDocument();
    expect(within(table).getAllByTestId("uk-net-amount")).toHaveLength(2);

    // mobile cards carry the same fields
    const cards = document.querySelector(".pub-item-cards");
    expect(within(cards).getAllByText("Net amount")).toHaveLength(2);
    expect(within(cards).getAllByText("VAT rate")).toHaveLength(2);
    expect(within(cards).getByText("0% (zero-rated)")).toBeInTheDocument();

    expect(screen.getByTestId("uk-total-excluding-vat")).toHaveTextContent("Total excluding VAT");
    expect(screen.getByTestId("uk-total-excluding-vat")).toHaveTextContent("130.00");
    expect(screen.getByTestId("uk-vat-total")).toHaveTextContent("20.00");
  });

  it("uk_vat_layout false: the page is as before", async () => {
    m.getView.mockResolvedValue(view(false));
    renderPage();
    expect(await screen.findByTestId("seller-registration")).toHaveTextContent("VAT Registration Number: GB987654321");
    expect(screen.queryByText("Tax point (time of supply)")).toBeNull();
    expect(screen.queryByTestId("seller-vat-number")).toBeNull();
    expect(screen.queryByText("Net amount")).toBeNull();
    expect(screen.queryByText("VAT rate")).toBeNull();
    expect(screen.queryByTestId("uk-total-excluding-vat")).toBeNull();
    expect(screen.queryByTestId("uk-vat-total")).toBeNull();
  });
});
