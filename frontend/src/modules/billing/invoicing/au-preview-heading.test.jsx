import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// Testing round of 30 Dec 2026: the invoice preview of an Australian company on automatic GST, with the server's estimate.
// An `it.fails` test is an expected failure: it turns red as soon as the item it names is merged. Make it a plain `it` then.

const estimateInvoice = vi.fn();
vi.mock("../../../service/billingService", () => ({ governedTaxApi: { estimateInvoice: (...a) => estimateInvoice(...a) } }));

import InvoicePDFPreview from "./invoice-pdf-preview";
import { useTaxEstimate } from "../tax/tax-estimate";

const SELLER = { id: 2, legal_name: "Test AU Pty Ltd", address_line1: "1 George Street", city: "Sydney", postal_code: "2000", country_code: "AU",
  primary_tax_id: "••••0001", primary_tax_id_type: "ABN", is_default: false };
const LINE = { product_id: 1, description: "SaaS Plan", quantity: 1, unit_price: 200, discount_percentage: 0, tax_percentage: 0 };

function Preview() {
  const estimate = useTaxEstimate({ customer_id: 1, seller_entity_id: 2, items: [{ product_id: 1, quantity: 1, unit_price: 200 }] }, [0]);
  return <InvoicePDFPreview form={{ currency: "AUD" }} lineItems={[LINE]} totals={{ subtotal: 200, total: 200 }} orgSettings={{ company_name: "AMAZONS" }}
    seller={SELLER} governed estimate={estimate} customerName="Test customer Melbourne Ltd" />;
}

const headings = () => screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent.toUpperCase());

describe("Invoice preview of an Australian company on automatic GST", () => {
  beforeEach(() => {
    estimateInvoice.mockResolvedValue({ action: "estimated", document_title: "Tax Invoice", totals: { subtotal: "200.00", tax_amount: "20.00", total_amount: "220.00" },
      lines: [{ line_number: 1, tax_rate: "10", tax_amount: "20.00", line_total: "220.00" }] });
  });

  it("is headed by the company that bills, with its ABN and the estimated GST", async () => {
    render(<Preview />);
    expect(await screen.findByText(/220\.00/)).toBeInTheDocument();
    expect(screen.getByText("Test AU Pty Ltd")).toBeInTheDocument();
    expect(screen.getByText(/^ABN no\. /)).toBeInTheDocument();
    expect(screen.queryByText("AMAZONS")).toBeNull();
  });

  it.fails("item 256: has the heading of the PDF, Tax Invoice", async () => {
    render(<Preview />);
    await screen.findByText("Test AU Pty Ltd");
    await vi.waitFor(() => expect(headings()).toContain("TAX INVOICE"), { timeout: 1500 });
  });
});
