import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import InvoicePDFPreview from "./invoice-pdf-preview";

// R3 follow-up 2: the browser only holds masked tax numbers, so this preview must never produce a document
// (download or print) and must say that the issued invoice carries the full numbers.
const props = {
  form: { currency: "USD", invoice_number: "INV-1" },
  lineItems: [],
  totals: {},
  orgSettings: { company_name: "Acme", gst_number: "••••1Z5" },
  customerName: "Buyer",
};

describe("InvoicePDFPreview", () => {
  it("is labelled as a preview whose tax numbers are shown in full on the issued invoice", () => {
    render(<InvoicePDFPreview {...props} />);
    expect(screen.getByRole("note")).toHaveTextContent(/Preview — tax numbers are shown in full on the issued invoice/);
  });

  it("offers no browser download or print of a document with masked numbers", () => {
    render(<InvoicePDFPreview {...props} />);
    expect(screen.queryByRole("button", { name: /download/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /print/i })).not.toBeInTheDocument();
  });
});
