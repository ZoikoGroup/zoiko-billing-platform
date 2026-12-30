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

describe("InvoicePDFPreview: issuing company and watermark (items 0 and 77)", () => {
  const org = { company_name: "Parent Org India", address_line1: "9 Parent Road", gst_number: "••••1Z5" };
  const uk = { id: 2, legal_name: "Brightwater UK Ltd", address_line1: "1 Test Street", city: "London", postal_code: "EC1A 1AA", country_code: "GB",
    primary_tax_id: "••••6789", primary_tax_id_type: "VAT", is_default: false };

  it("a further company prints its own name, address and VAT number, never the organization's", () => {
    render(<InvoicePDFPreview {...props} orgSettings={org} seller={uk} governed />);
    expect(screen.getByText("Brightwater UK Ltd")).toBeInTheDocument();
    expect(screen.getByText(/1 Test Street/)).toBeInTheDocument();
    expect(screen.getByText("VAT no. ••••6789")).toBeInTheDocument();
    expect(screen.queryByText(/Parent Org India|9 Parent Road|1Z5/)).toBeNull();
  });

  it("the default company on manual tax keeps Billing Settings", () => {
    render(<InvoicePDFPreview {...props} orgSettings={org} seller={{ ...uk, is_default: true }} />);
    expect(screen.getByText("Parent Org India")).toBeInTheDocument();
  });

  it("shows the typed watermark, and nothing when it is empty", () => {
    const { rerender } = render(<InvoicePDFPreview {...props} orgSettings={{ ...org, invoice_watermark: "COPY" }} />);
    expect(screen.getByTestId("preview-watermark")).toHaveTextContent("COPY. It prints on every invoice");
    rerender(<InvoicePDFPreview {...props} orgSettings={{ ...org, invoice_watermark: " " }} />);
    expect(screen.queryByTestId("preview-watermark")).toBeNull();
  });
});

it("item 256: the heading is the country's own", () => {
  const { rerender } = render(<InvoicePDFPreview {...props} estimate={{ documentTitle: "Tax Invoice" }} />);
  expect(screen.getByTestId("preview-heading")).toHaveTextContent("Tax Invoice");
  rerender(<InvoicePDFPreview {...props} />);
  expect(screen.getByTestId("preview-heading")).toHaveTextContent(/^Invoice$/);
});
