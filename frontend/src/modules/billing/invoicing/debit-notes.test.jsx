import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// R2-12: debit notes list and detail (P1-6 backend): list with load more, detail with the tax lines, the GST
// split and the IRP facts, PDF download, void for the finance approver only, and the role gate.

const m = vi.hoisted(() => ({
  role: "billing_admin", list: vi.fn(), get: vi.fn(), voidDebit: vi.fn(), pdf: vi.fn(), flow: vi.fn(), invoices: vi.fn(),
}));
vi.mock("../../../context/AuthContext", () => ({ useAuth: () => ({ role: m.role, user: { id: 7 } }) }));
vi.mock("../tax/governed-debit-note", () => ({ default: ({ invoiceId, taxLine }) => <div role="dialog">debit form {invoiceId} {taxLine}</div> }));
vi.mock("../../../service/billingService", () => ({
  creditNoteApi: { flow: (...a) => m.flow(...a) },
  invoiceApi: { list: (...a) => m.invoices(...a) },
  governedTaxApi: {
    listDebitNotes: (...a) => m.list(...a), getDebitNote: (...a) => m.get(...a),
    voidDebit: (...a) => m.voidDebit(...a), downloadDebitNotePdf: (...a) => m.pdf(...a),
  },
}));

import DebitNotesPage from "./debit-notes";
import DebitNoteDetailPage from "./debit-note-detail";

const NOTE = {
  id: 3, debit_note_number: "DN/2026-27/00001", invoice_id: 11, invoice_number: "INV-11", customer_id: 8, customer_name: "Globex India",
  status: "ISSUED", currency: "INR", subtotal: "100.00", tax_amount: "18.00", total_amount: "118.00", issue_date: "2026-06-15",
  reason: "Additional usage", voided_at: null, voided_reason: null,
  tax_lines: [{ component_code: "IN-CGST", rate_percent: "9", taxable_base: "100.00", tax_amount: "9.00", tax_quote_line_id: 1 },
              { component_code: "IN-SGST", rate_percent: "9", taxable_base: "100.00", tax_amount: "9.00", tax_quote_line_id: 1 }],
  tax_split: [{ component_code: "IN-CGST", label: "CGST", rate_percent: "9", tax_amount: "9.00" },
              { component_code: "IN-SGST", label: "SGST", rate_percent: "9", tax_amount: "9.00" }],
  einvoice: null,
};

function renderList(at = "/billing/debit-notes") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route path="/billing/debit-notes" element={<DebitNotesPage />} />
        <Route path="/billing/debit-notes/:id" element={<div>detail page</div>} />
      </Routes>
    </MemoryRouter>,
  );
}
function renderDetail() {
  return render(
    <MemoryRouter initialEntries={["/billing/debit-notes/3"]}>
      <Routes><Route path="/billing/debit-notes/:id" element={<DebitNoteDetailPage />} /></Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.role = "billing_admin";
  m.list.mockResolvedValue({ items: [NOTE], next_cursor: null });
  m.get.mockResolvedValue(NOTE);
});
afterEach(cleanup);

describe("debit note list", () => {
  it("lists notes with invoice, customer, status and total, and opens the detail", async () => {
    renderList();
    const number = await screen.findByText("DN/2026-27/00001");
    expect(screen.getAllByText("INV-11").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Globex India").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Issued").length).toBeGreaterThan(0);
    fireEvent.click(number);
    expect(await screen.findByText("detail page")).toBeInTheDocument();
  });

  it("shows an empty state that points at the invoice", async () => {
    m.list.mockResolvedValue({ items: [], next_cursor: null });
    renderList();
    expect(await screen.findByText("No debit notes yet")).toBeInTheDocument();
    expect(screen.getAllByText(/New debit note/).length).toBeGreaterThan(0);
  });

  it("loads the next page", async () => {
    m.list.mockResolvedValueOnce({ items: [NOTE], next_cursor: "abc" })
      .mockResolvedValueOnce({ items: [{ ...NOTE, id: 4, debit_note_number: "DN/2026-27/00002" }], next_cursor: null });
    renderList();
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("DN/2026-27/00002")).toBeInTheDocument();
    expect(m.list).toHaveBeenLastCalledWith({ limit: 50, cursor: "abc" });
    expect(screen.getByText("DN/2026-27/00001")).toBeInTheDocument();
  });

  it("shows the error and refuses roles that may not read", async () => {
    m.list.mockRejectedValue(new Error("boom"));
    renderList();
    expect(await screen.findByText("boom")).toBeInTheDocument();
    cleanup();
    m.role = "auditor";
    renderList();
    expect(screen.getByRole("alert")).toHaveTextContent(/org admins, billing admins and finance approvers/);
  });
});

describe("one way to start a debit note (item 92)", () => {
  const GOVERNED = { flow: "governed", invoice_id: 11, invoice_number: "INV-11", debit_tax_line: "An additional charge on INV-11. VAT is added at the original 20%." };

  it("opens the invoice's own form when it is started from the invoice", async () => {
    m.flow.mockResolvedValue(GOVERNED);
    renderList("/billing/debit-notes?invoice_id=11");
    expect(await screen.findByText(/debit form 11 An additional charge on INV-11/)).toBeInTheDocument();
    expect(m.flow).toHaveBeenCalledWith({ invoice_id: "11" });
  });

  it("offers only invoices with automatic tax from this page", async () => {
    m.flow.mockResolvedValue(GOVERNED);
    m.invoices.mockResolvedValue({ items: [
      { id: 11, invoice_number: "INV-11", customer_name: "Globex", total_amount: "120.00", currency: "GBP", governed_tax: true },
      { id: 12, invoice_number: "INV-12", customer_name: "Initech", total_amount: "50.00", currency: "GBP", governed_tax: false }] });
    renderList();
    fireEvent.click(await screen.findByRole("button", { name: "New debit note" }));
    const pick = await screen.findByLabelText("Invoice");
    expect(within(pick).queryByText(/INV-12/)).not.toBeInTheDocument();
    fireEvent.change(pick, { target: { value: "11" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText(/debit form 11/)).toBeInTheDocument();
  });

  it("says what to do for an invoice whose tax was typed by hand", async () => {
    m.flow.mockResolvedValue({ flow: "manual", invoice_id: 12, invoice_number: "INV-12" });
    renderList("/billing/debit-notes?invoice_id=12");
    expect(await screen.findByRole("alert")).toHaveTextContent(/INV-12 was entered by hand.*create a new invoice/);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("is not offered to a finance approver", async () => {
    m.role = "finance_approver";
    renderList();
    await screen.findByText("DN/2026-27/00001");
    expect(screen.queryByRole("button", { name: "New debit note" })).not.toBeInTheDocument();
  });
});

describe("debit note detail", () => {
  it("shows amounts, tax lines and the CGST / SGST split", async () => {
    renderDetail();
    expect(await screen.findByRole("heading", { name: /Debit note DN\/2026-27\/00001/ })).toBeInTheDocument();
    expect(screen.getByText("Additional usage")).toBeInTheDocument();
    const split = screen.getByLabelText("CGST / SGST / IGST split");
    expect(within(split).getByText("CGST")).toBeInTheDocument();
    expect(within(split).getByText("SGST")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "INV-11" })).toHaveAttribute("href", "/billing/invoices/11");
    expect(screen.queryByLabelText("e-Invoice (IRP)")).not.toBeInTheDocument();
  });

  it("shows the IRN and acknowledgement when the note has an IRP record", async () => {
    m.get.mockResolvedValue({ ...NOTE, einvoice: { state: "REGISTERED", doc_number: "DN/2026-27/00001", financial_year: "2026-27",
      seller_gstin_last4: "1ZV", irn: "b".repeat(64), ack_no: "99887766", ack_date: "2026-06-16T00:00:00Z", signed_qr: "x.y.z" } });
    renderDetail();
    const irp = await screen.findByLabelText("e-Invoice (IRP)");
    expect(within(irp).getByText("b".repeat(64))).toBeInTheDocument();
    expect(within(irp).getByText("99887766")).toBeInTheDocument();
  });

  it("downloads the PDF", async () => {
    m.pdf.mockResolvedValue();
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "Download PDF" }));
    await waitFor(() => expect(m.pdf).toHaveBeenCalledWith(3, "debit-note-DN-2026-27-00001.pdf"));
  });

  it("offers void to the finance approver only, and needs a reason", async () => {
    renderDetail();
    await screen.findByRole("heading", { name: /Debit note/ });
    expect(screen.queryByRole("button", { name: /Void/ })).not.toBeInTheDocument();
    cleanup();
    m.role = "finance_approver";
    m.voidDebit.mockResolvedValue({ ...NOTE, status: "VOIDED" });
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "Void, as Finance Approver" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Void debit note" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "too short" } });
    expect(within(dialog).getByRole("button", { name: "Void debit note" })).toBeDisabled();
    expect(m.voidDebit).not.toHaveBeenCalled();
    m.get.mockResolvedValue({ ...NOTE, status: "VOIDED", voided_reason: "raised in error" });
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "raised in error" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Void debit note" }));
    await waitFor(() => expect(m.voidDebit).toHaveBeenCalledWith(3, "raised in error"));
    expect(await screen.findByText(/^Voided: raised in error\. The number .* is never reused/)).toBeInTheDocument();
  });

  it("a Finance Approver cannot void the one they asked for, and is told why", async () => {
    m.role = "finance_approver";
    m.get.mockResolvedValue({ ...NOTE, created_by: 7 });
    renderDetail();
    expect(await screen.findByRole("button", { name: "Void, as Finance Approver" })).toBeDisabled();
    expect(screen.getByText(/a different Finance Approver must void it/)).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    m.get.mockRejectedValue(new Error("Debit note not found"));
    renderDetail();
    expect(await screen.findByText("Debit note not found")).toBeInTheDocument();
  });
});
