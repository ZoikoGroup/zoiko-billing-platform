import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, render, fireEvent, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

// Items 91 and 96: a credit note starts from the invoice's row, and an invoice settled by credit says "Credited".
vi.mock("../../../service/billingService", () => ({
  invoiceApi: { list: vi.fn(), get: vi.fn(), finalize: vi.fn(), sendEmail: vi.fn(), cancel: vi.fn(), bulkDelete: vi.fn() },
}));

import { invoiceApi } from "../../../service/billingService";
import InvoicingPage from "./invoice-list";

const inv = (id, status, over = {}) => ({ id, invoice_number: `INV-${id}`, status, issue_date: "2026-11-03", due_date: "2027-12-03",
  total_amount: 120, balance_due: 120, currency: "GBP", customer_name: "Acme", ...over });
const Where = () => { const l = useLocation(); return <p>{l.pathname + l.search}</p>; };

beforeEach(() => {
  invoiceApi.list.mockResolvedValue({ items: [inv(1, "draft"), inv(2, "sent"), inv(3, "paid", { balance_due: 0, paid_amount: 99, fully_credited: true }), inv(4, "cancelled")], total: 4 });
  render(<MemoryRouter initialEntries={["/billing/invoices"]}><Routes><Route path="/billing/invoices" element={<InvoicingPage />} /><Route path="*" element={<Where />} /></Routes></MemoryRouter>);
});

describe("the columns (item 138)", () => {
  it("always shows the key columns and lets the person add the others", async () => {
    window.localStorage.clear();
    const heads = async () => within(await screen.findByRole("table")).getAllByRole("columnheader").map((h) => h.textContent).filter(Boolean);
    expect(await heads()).toEqual(["Invoice", "Customer", "Invoice Date", "Due Date", "Total", "Balance", "Status", "Credit notes"]);
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Last Updated" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Due Date" }));
    expect(await heads()).toEqual(["Invoice", "Customer", "Invoice Date", "Total", "Balance", "Status", "Credit notes", "Last Updated"]);
    window.localStorage.clear();
  });
});

describe("credit note from the invoice list", () => {
  it("is offered on issued invoices only and opens the one credit note flow", async () => {
    const table = within(await screen.findByRole("table"));
    expect(table.queryByRole("button", { name: "Create credit note for INV-1" })).not.toBeInTheDocument();
    expect(table.queryByRole("button", { name: "Create credit note for INV-4" })).not.toBeInTheDocument();
    expect(table.queryByRole("button", { name: "Create credit note for INV-3" })).not.toBeInTheDocument();      // nothing left to credit
    fireEvent.click(table.getByRole("button", { name: "Create credit note for INV-2" }));
    expect(await screen.findByText("/billing/credit-notes?invoice_id=2")).toBeInTheDocument();
  });

  it("shows Credited, not Paid, for an invoice settled by credit notes", async () => {
    const table = within(await screen.findByRole("table"));
    expect(table.getByText("Credited")).toBeInTheDocument();
    expect(table.queryByText("Paid")).not.toBeInTheDocument();
    expect(table.queryByText(/99\.00/)).not.toBeInTheDocument();       // no money came in
  });
});
