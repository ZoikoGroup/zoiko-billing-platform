import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// Item 397: the customer's page prints the server's texts of the new VAT invoice; an older invoice keeps the page it had.

const m = vi.hoisted(() => ({ getView: vi.fn() }));
vi.mock("../service/billingService", () => ({ publicInvoiceApi: { getView: (...a) => m.getView(...a), createCheckout: vi.fn() } }));

import PublicInvoicePage from "./PublicInvoicePage";

const line = (term, net, tax, gross) => ({ title: "Booster Lite 30GB", detail: `SIM-only plan, ${term}`, notes: [], qty: "1", net_unit: net, gross_unit: gross, rate: "20%", net, tax, gross });
const DOC = {
  title: "VAT INVOICE", number: "INV/2027/00001", currency: "GBP", tax_word: "VAT", test_banner: null, brand: "Example Mobile", brand_country: "UK",
  supplier: { name: "Example Mobile UK Ltd", lines: ["1 Test Street", "VAT No: GB123456789"] },
  details: [["Invoice date", "31 Dec 2026"], ["VAT tax point", "31 Dec 2026"]],
  bill_to: { name: "Sample Buyer Ltd", lines: ["2 Sample Road", "Account: C-1"] },
  balance: { label: "BALANCE DUE / GBP", amount: "£37.60", note: "Pay by 30 January 2027" }, service_period: "1–31 Jan 2027",
  columns: ["Description", "Qty", "Net/unit", "Gross/unit", "Rate", "Net", "VAT", "Gross"],
  lines: [line("12-month term", "£16.49", "£3.30", "£19.79"), line("24-month term", "£14.84", "£2.97", "£17.81")],
  statements: ["Prices include VAT where applicable."],
  summary: { title: "VAT SUMMARY", columns: ["VAT rate", "Taxable net", "VAT charged"], rows: [["20%", "£31.33", "£6.27"]] },
  totals: [{ label: "Subtotal excluding VAT", value: "£31.33", kind: "" }, { label: "VAT at 20%", value: "£6.27", kind: "" },
    { label: "Total including VAT", value: "£37.60", kind: "total" }, { label: "Payments / credits allocated", value: "£0.00", kind: "" }],
  balance_payable: "£37.60", payment: { quote: "Quote INV/2027/00001 when making payment.", instructions: ["Pay by bank transfer."], support: "" },
  footer: "Example Mobile UK Ltd",
};
const VIEW = {
  invoice_number: DOC.number, status: "sent", currency: "GBP", total_amount: "37.60", balance_due: "37.60", tax_amount: "6.27", items: [],
  customer: { name: "Sample Buyer" }, company: { name: "Example Mobile UK Ltd" }, uk_vat_layout: true,
  payment: { payable: true, balance_due: "37.60", gateways: [], stripe: { configured: true } },
};

async function open(view) {
  m.getView.mockResolvedValue(view);
  render(<MemoryRouter initialEntries={["/invoice/t"]}><Routes><Route path="/invoice/:id" element={<PublicInvoicePage />} /></Routes></MemoryRouter>);
  return view.vat_invoice ? screen.findByTestId("vat-invoice") : screen.findByText("Invoice Details");
}

afterEach(cleanup);

describe("VAT invoice page (item 397)", () => {
  it("shows the document, its totals and one way to pay", async () => {
    const doc = await open({ ...VIEW, vat_invoice: DOC });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("VAT INVOICE");
    const [lines, summary] = within(doc).getAllByRole("table");
    expect(within(lines).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(DOC.columns);
    expect(within(lines).getAllByRole("row")[1]).toHaveTextContent("Booster Lite 30GBSIM-only plan, 12-month term1£16.49£19.7920%£16.49£3.30£19.79");
    expect(summary).toHaveTextContent("20%£31.33£6.27");
    for (const text of ["Service period: 1–31 Jan 2027", "Pay by 30 January 2027", "Account: C-1", "Prices include VAT where applicable.", "Quote INV/2027/00001 when making payment."]) {
      expect(within(doc).getByText(text)).toBeInTheDocument();
    }
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByText("Financial Summary")).toBeNull();
    expect(document.body).not.toHaveTextContent("TEST —");
  });

  it("shows the test banner when the server says so", async () => {
    expect(await open({ ...VIEW, vat_invoice: { ...DOC, test_banner: "TEST — NOT A VALID VAT INVOICE" } })).toHaveTextContent("TEST — NOT A VALID VAT INVOICE");
  });

  it("keeps the earlier page for an invoice issued before", async () => {
    await open({ ...VIEW, vat_invoice: null });
    expect(screen.getByText("Financial Summary")).toBeInTheDocument();
    expect(screen.queryByTestId("vat-invoice")).toBeNull();
  });
});
