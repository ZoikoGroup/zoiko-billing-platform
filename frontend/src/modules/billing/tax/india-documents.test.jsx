import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// R2-12: the CGST / SGST / IGST split and the IRP (e-invoice) facts on the invoice tax panel, and the debit note
// create flow. Not-applicable invoices (no IRP record, not pending) show no IRP panel.

const m = vi.hoisted(() => ({
  user: { role: "billing_admin" },
  summary: vi.fn(), einvoice: vi.fn(), latestOperation: vi.fn(), creditable: vi.fn(), previewDebit: vi.fn(),
  createDebit: vi.fn(), downloadInvoicePdf: vi.fn(),
}));
vi.mock("../../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => m.user }));
vi.mock("../../../service/billingService", () => ({
  governedTaxApi: {
    invoiceSummary: (...a) => m.summary(...a),
    einvoice: (...a) => m.einvoice(...a),
    latestOperation: (...a) => m.latestOperation(...a),
    creditable: (...a) => m.creditable(...a),
    previewDebit: (...a) => m.previewDebit(...a),
    createDebit: (...a) => m.createDebit(...a),
    downloadInvoicePdf: (...a) => m.downloadInvoicePdf(...a),
    requestQuote: vi.fn(),
  },
}));

import GovernedTaxPanel from "./governed-tax-panel";
import GovernedDebitNoteModal from "./governed-debit-note";
import { EInvoiceFacts, GstSplit, splitGst } from "./india-statutory";

const comp = (code, rate, amount) => ({ component_code: code, label: code, rate_percent: rate, tax_amount: amount, rate_source: "REGISTRY", rate_version_id: 1 });
const summaryOf = (components) => ({
  invoice_id: 11, governed: true, status: "SENT", tax_date: "2026-06-01", currency: "INR", freshness: { status: "COMMITTED" },
  engine_label: "Zoiko rule pack IN-GST", totals: { subtotal: "1000.00", discount_amount: "0.00", tax_amount: "180.00", total_amount: "1180.00" },
  lines: [{ line_number: 1, outcome: "STANDARD", components }, { line_number: 2, outcome: "STANDARD", components }],
  warnings: [], blocking_reasons: [], can_issue: true,
});
const REGISTERED = {
  state: "REGISTERED", doc_number: "INV/2026-27/0001", financial_year: "2026-27", seller_gstin_last4: "1ZV",
  irn: "a".repeat(64), ack_no: "112010000123456", ack_date: "2026-06-02T10:00:00Z", signed_qr: "eyJhbGciOi.signed.qr", last_error_code: null,
};

function renderPanel() {
  return render(<MemoryRouter><GovernedTaxPanel invoiceId={11} currency="INR" /></MemoryRouter>);
}

beforeEach(() => {
  vi.clearAllMocks();
  m.user = { role: "billing_admin" };
  m.einvoice.mockRejectedValue(Object.assign(new Error("not found"), { status: 404 }));
  m.latestOperation.mockRejectedValue(Object.assign(new Error("not found"), { status: 404 }));
});
afterEach(cleanup);

describe("GST split", () => {
  it("groups components by CGST / SGST in statutory order and adds amounts exactly", () => {
    const rows = splitGst([comp("IN-SGST", "9", "45.005"), comp("IN-CGST", "9", "45.005"), comp("IN-CGST", "9", "45.010"), comp("GB-VAT", "20", "1.00")]);
    expect(rows.map((r) => [r.label, r.rate_percent, r.tax_amount])).toEqual([["CGST", 9, "90.015"], ["SGST", 9, "45.005"]]);
    expect(splitGst([comp("GB-VAT", "20", "1.00")])).toEqual([]);
    expect(splitGst([comp("IN-UTGST", "9", "10.00"), comp("IN-CGST", "9", "10.00")]).map((r) => r.label)).toEqual(["CGST", "UTGST"]);
  });

  it("shows CGST + SGST for an intra-state invoice on the tax panel", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-CGST", "9", "90.00"), comp("IN-SGST", "9", "90.00")]));
    renderPanel();
    const split = await screen.findByLabelText("CGST / SGST / IGST split");
    expect(within(split).getByText("CGST")).toBeInTheDocument();
    expect(within(split).getByText("SGST")).toBeInTheDocument();
    expect(within(split).queryByText("IGST")).not.toBeInTheDocument();
    expect(within(split).getAllByText(/180\.00/).length).toBe(2);                // 2 lines x 90.00 per component
  });

  it("shows a single IGST line for an inter-state invoice", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    renderPanel();
    const split = await screen.findByLabelText("CGST / SGST / IGST split");
    expect(within(split).getByText("IGST")).toBeInTheDocument();
    expect(within(split).getByText("18%")).toBeInTheDocument();
    expect(within(split).queryByText("CGST")).not.toBeInTheDocument();
  });

  it("shows no split for a non-India invoice", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("GB-VAT", "20", "200.00")]));
    renderPanel();
    await screen.findByText("Governed tax");
    expect(screen.queryByLabelText("CGST / SGST / IGST split")).not.toBeInTheDocument();
    expect(render(<GstSplit components={[]} currency="GBP" />).container).toBeEmptyDOMElement();
  });
});

describe("IRP status", () => {
  it("is absent for an invoice that is not an IRN document", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    renderPanel();
    await screen.findByText("Governed tax");
    await waitFor(() => expect(m.einvoice).toHaveBeenCalledWith(11, "invoice"));
    expect(screen.queryByLabelText("e-Invoice (IRP)")).not.toBeInTheDocument();
  });

  it("shows IRN, acknowledgement and the signed QR when registered, with the seller GSTIN masked", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    m.einvoice.mockResolvedValue(REGISTERED);
    renderPanel();
    const irp = await screen.findByLabelText("e-Invoice (IRP)");
    expect(within(irp).getByText("Registered with the IRP")).toBeInTheDocument();
    expect(within(irp).getByText("a".repeat(64))).toBeInTheDocument();
    expect(within(irp).getByText("112010000123456")).toBeInTheDocument();
    expect(within(irp).getByText("ending 1ZV")).toBeInTheDocument();
    expect(within(irp).getByLabelText("Signed QR payload")).toHaveTextContent("eyJhbGciOi.signed.qr");
  });

  it("shows STATUTORY_PENDING from the finalize operation while there is no IRN yet", async () => {
    m.summary.mockResolvedValue({ ...summaryOf([comp("IN-IGST", "18", "180.00")]), status: "DRAFT" });
    m.latestOperation.mockResolvedValue({ state: "STATUTORY_PENDING", next_action: "Finalize again once the portal is reachable." });
    renderPanel();
    const irp = await screen.findByLabelText("e-Invoice (IRP)");
    expect(within(irp).getByRole("status")).toHaveTextContent(/STATUTORY_PENDING/);
    expect(within(irp).getByRole("status")).toHaveTextContent(/Finalize again once the portal is reachable/);
    expect(within(irp).queryByText(/Acknowledgement number/)).not.toBeInTheDocument();
  });

  it.each([
    ["PENDING", /Registration pending/], ["REJECTED", /Rejected by the IRP/], ["REVIEW_REQUIRED", /Needs review/], ["CANCELLED", /IRN cancelled/],
  ])("renders the %s state as text", (state, text) => {
    render(<EInvoiceFacts einvoice={{ ...REGISTERED, state, irn: state === "CANCELLED" ? REGISTERED.irn : null, signed_qr: null, last_error_code: "IRP_2150" }} />);
    expect(screen.getByLabelText("e-Invoice (IRP)")).toHaveTextContent(text);
    expect(screen.queryByLabelText("Signed QR payload")).not.toBeInTheDocument();
  });

  it("a rejected invoice names the authority code and keeps the document number", () => {
    render(<EInvoiceFacts einvoice={{ ...REGISTERED, state: "REJECTED", irn: null, signed_qr: null, last_error_code: "IRP_2150" }} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/IRP_2150/);
    expect(screen.getByText(/INV\/2026-27\/0001/)).toBeInTheDocument();
  });
});

describe("debit note from the invoice", () => {
  const creditable = {
    invoice_id: 11, invoice_number: "INV-11", currency: "INR", status: "SENT",
    lines: [{ invoice_item_id: 51, line_number: 1, description: "Consulting", net: "1000.00" }], credit_notes: [],
  };

  const openDebit = () => render(<MemoryRouter><GovernedDebitNoteModal open invoiceId={11} onClose={() => {}} /></MemoryRouter>);

  it("is not started from the tax section, which keeps the PDF and list links", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    renderPanel();
    expect(await screen.findByRole("button", { name: "Download tax invoice PDF" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Debit notes" })).toHaveAttribute("href", "/billing/debit-notes");
    expect(screen.queryByRole("button", { name: "Create debit note" })).not.toBeInTheDocument();
  });

  it("previews from the server, then issues, and refuses bad input without calling the API", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    m.creditable.mockResolvedValue(creditable);
    m.previewDebit.mockResolvedValue({ subtotal: "100.00", tax_amount: "18.00", total_amount: "118.00", currency: "INR",
      lines: [{ invoice_item_id: 51, line_number: 1, net_amount: "100.00", components: [{ component_code: "IN-IGST", rate_percent: "18", tax_amount: "18.00" }] }] });
    m.createDebit.mockResolvedValue({ id: 3, debit_note_number: "DN/2026-27/00001", total_amount: "118.00", currency: "INR" });
    openDebit();
    const dialog = await screen.findByRole("dialog");
    const amount = await within(dialog).findByLabelText("Additional net amount for line 1");
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/Enter an amount for at least one line/)).toBeInTheDocument();
    fireEvent.change(amount, { target: { value: "100.1234" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/up to 3 decimal places/)).toBeInTheDocument();
    fireEvent.change(amount, { target: { value: "100.00" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/Give a reason/)).toBeInTheDocument();
    expect(m.previewDebit).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("button", { name: "Issue debit note" })).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Additional usage" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    const preview = await within(dialog).findByLabelText("Debit note preview");
    expect(preview).toHaveTextContent(/IGST 18%/);
    expect(preview).toHaveTextContent(/Total/);
    expect(m.previewDebit).toHaveBeenCalledWith(11, { lines: [{ invoice_item_id: 51, net_amount: "100.00" }], reason: "Additional usage" });
    expect(m.createDebit).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Issue debit note" }));
    expect(await within(dialog).findByText(/Debit note DN\/2026-27\/00001 issued/)).toBeInTheDocument();
    expect(m.createDebit).toHaveBeenCalledWith(11, { lines: [{ invoice_item_id: 51, net_amount: "100.00" }], reason: "Additional usage" });
  });

  it("says it waits for approval when a Finance Approver decides it, never an undefined number", async () => {
    m.creditable.mockResolvedValue(creditable);
    m.previewDebit.mockResolvedValue({ subtotal: "5.00", tax_amount: "0.90", total_amount: "5.90", currency: "INR", lines: [] });
    m.createDebit.mockResolvedValue({ status: "pending_approval", request_id: 9, kind: "debit_note" });
    openDebit();
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(await within(dialog).findByLabelText("Additional net amount for line 1"), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Extra usage" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByLabelText("Debit note preview");
    fireEvent.click(within(dialog).getByRole("button", { name: "Issue debit note" }));
    expect(await within(dialog).findByText(/Waiting for approval/)).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent(/undefined/);
  });

  it("shows the server's refusal", async () => {
    m.summary.mockResolvedValue(summaryOf([comp("IN-IGST", "18", "180.00")]));
    m.creditable.mockResolvedValue(creditable);
    m.previewDebit.mockRejectedValue(new Error("Invoice line 51 is not part of this invoice's tax snapshot."));
    openDebit();
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(await within(dialog).findByLabelText("Additional net amount for line 1"), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Extra usage" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/not part of this invoice's tax snapshot/)).toBeInTheDocument();
  });
});
