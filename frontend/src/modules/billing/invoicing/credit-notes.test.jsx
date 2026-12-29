import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Items 91 and 93 (28 Dec 2026): every Credit Note button opens this page, and the invoice decides which form is shown.

const m = vi.hoisted(() => ({ role: "billing_admin", flow: vi.fn(), list: vi.fn(), create: vi.fn(), approve: vi.fn(), issue: vi.fn(), invoice: vi.fn(), invoices: vi.fn(), customers: vi.fn() }));
vi.mock("../../../context/AuthContext", () => ({ useAuth: () => ({ role: m.role, user: { id: 1, role: m.role } }) }));
vi.mock("../tax/governed-credit-note", () => ({ default: ({ invoiceId, taxLine }) => <div role="dialog" aria-label="governed form">{invoiceId} {taxLine}</div> }));
vi.mock("../../../service/billingService", async (importOriginal) => {
  const real = await importOriginal();
  return {
    ...real,
    creditNoteApi: { ...real.creditNoteApi, flow: (...a) => m.flow(...a), list: (...a) => m.list(...a), create: (...a) => m.create(...a),
      approve: (...a) => m.approve(...a), issue: (...a) => m.issue(...a) },
    invoiceApi: { ...real.invoiceApi, get: (...a) => m.invoice(...a), list: (...a) => m.invoices(...a) },
    customerApi: { ...real.customerApi, list: (...a) => m.customers(...a) },
    settingsApi: { ...real.settingsApi, get: vi.fn().mockResolvedValue({ base_currency: "GBP" }), getConfig: vi.fn().mockResolvedValue({ base_currency: "GBP" }) },
  };
});

import CreditNotesPage from "./credit-notes";

const LINE = "VAT is reversed from INV/2026/00002 at the original 20%.";
const GOVERNED = { flow: "governed", invoice_id: 2, invoice_number: "INV/2026/00002", tax_line: LINE, message: null };
const REFUSAL = "This company's VAT is worked out automatically, so a credit has to come from the invoice it corrects. Choose the invoice.";
const NOTE = { id: 7, credit_note_number: "CN/2026/00001", customer_id: 5, customer_name: "Acme Co", status: "draft", currency: "GBP",
  total_amount: "120.00", remaining_amount: "120.00", invoice_id: 2, invoice_number: "INV/2026/00002", governed_tax: true, issue_date: "2026-12-28" };

const open = (at = "/billing/credit-notes") => render(<MemoryRouter initialEntries={[at]}><CreditNotesPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  m.role = "billing_admin";
  m.list.mockResolvedValue({ items: [], total: 0 });
  m.customers.mockResolvedValue({ items: [{ id: 5, company_name: "Acme Co", display_name: "Acme Co" }] });
  m.invoices.mockResolvedValue({ items: [
    { id: 2, invoice_number: "INV/2026/00002", customer_id: 5, status: "sent", total_amount: "120.00", currency: "GBP", governed_tax: true },
    { id: 3, invoice_number: "INV/2026/00003", customer_id: 5, status: "sent", total_amount: "50.00", currency: "GBP", governed_tax: false }] });
  m.flow.mockResolvedValue({ flow: "manual" });
});
afterEach(cleanup);

describe("the invoice decides the form", () => {
  it("a governed invoice opens its own form from the invoice page or the invoice list", async () => {
    m.flow.mockResolvedValue(GOVERNED);
    open("/billing/credit-notes?invoice_id=2");
    expect(await screen.findByRole("dialog", { name: "governed form" })).toHaveTextContent(LINE);
    expect(m.flow).toHaveBeenCalledWith({ invoice_id: "2" });
    expect(m.create).not.toHaveBeenCalled();
  });

  it("choosing a governed invoice on this page opens the same form", async () => {
    open("/billing/credit-notes?create=1");
    const pick = await screen.findByLabelText("Invoice");
    await within(pick).findByText(/INV\/2026\/00002/);
    m.flow.mockResolvedValue(GOVERNED);
    fireEvent.change(pick, { target: { value: "2" } });
    expect(await screen.findByRole("dialog", { name: "governed form" })).toHaveTextContent(LINE);
  });

  it("a manual-tax invoice opens today's form, filled in", async () => {
    m.flow.mockResolvedValue({ flow: "manual", invoice_id: 3, invoice_number: "INV/2026/00003" });
    m.invoice.mockResolvedValue({ id: 3, invoice_number: "INV/2026/00003", customer_id: 5, currency: "GBP", total_amount: "50.00", tax_amount: "0", subtotal: "50.00" });
    open("/billing/credit-notes?invoice_id=3");
    expect(await screen.findByPlaceholderText("Reason for credit note")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "governed form" })).not.toBeInTheDocument();
  });

  it.each([[true, "10.00", true], [true, "0", false], [false, "10.00", false]])("printed reason %s, tax %s: the Australian hint shows %s", async (printed, tax, shown) => {
    m.flow.mockResolvedValue({ flow: "manual", invoice_id: 3, invoice_number: "INV/2026/00003", reason_is_printed: printed });
    m.invoice.mockResolvedValue({ id: 3, invoice_number: "INV/2026/00003", customer_id: 5, currency: "AUD", total_amount: "110.00", tax_amount: tax });
    open("/billing/credit-notes?invoice_id=3");
    await screen.findByPlaceholderText("Reason for credit note");
    expect(await screen.findByText(shown ? "This will be printed on the adjustment note as the explanation." : "Your approver sees it; the customer never does.")).toBeInTheDocument();
  });

  it("without an invoice a governed company is told to choose one before anything is typed", async () => {
    m.flow.mockResolvedValue({ flow: "needs_invoice", message: REFUSAL });
    open("/billing/credit-notes?create=1");
    expect(await screen.findByTestId("needs-invoice")).toHaveTextContent(REFUSAL);
    expect(screen.queryByPlaceholderText("Reason for credit note")).not.toBeInTheDocument();
    expect(screen.queryByText(/tax type/i)).not.toBeInTheDocument();
  });
});

describe("the list", () => {
  const table = async () => within(await screen.findByRole("table"));
  it("sends an approver to the note's own page, where the reason is asked, and offers nothing the server refuses", async () => {
    m.role = "finance_approver";
    m.list.mockResolvedValue({ items: [NOTE], total: 1 });
    open();
    expect((await table()).getByRole("button", { name: "Review CN/2026/00001" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create credit note" })).not.toBeInTheDocument();
    fireEvent.click((await table()).getByRole("button", { name: "More actions for CN/2026/00001" }));
    expect(screen.getAllByRole("menuitem").map((i) => i.textContent)).toEqual(["Open"]);
  });

  it("shows number, invoice, customer, total, status, issued date and what it was applied to", async () => {
    m.list.mockResolvedValue({ items: [{ ...NOTE, status: "fully_applied", remaining_amount: "0", seller_country: "GB", issued_at: "2026-12-29T10:00:00",
      applied_to: [{ invoice_id: 2, invoice_number: "INV/2026/00002", amount: "120.00" }] }], total: 1 });
    open();
    const t = await table();
    expect(t.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Number", "Invoice", "Customer", "Total", "Status", "Issued date", "Applied to", "Actions"]);
    expect(t.getAllByRole("link", { name: "INV/2026/00002" })).toHaveLength(2);
    expect(t.getByText("29 Dec 2026")).toBeInTheDocument();
    expect(t.getByText("Issued and applied")).toBeInTheDocument();
  });

  it("filters by what is waiting and what is not applied, and offers Apply on an issued note", async () => {
    m.list.mockResolvedValue({ items: [{ ...NOTE, status: "issued" }], total: 1 });
    open();
    const t = await table();
    expect(t.getByText("Not applied yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Issued, not applied" }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ status: "issued,partially_applied", sort_by: "created_at", sort_order: "desc" })));
    fireEvent.click(screen.getByRole("button", { name: "Awaiting approval" }));
    await waitFor(() => expect(m.list).toHaveBeenLastCalledWith(expect.objectContaining({ status: "draft" })));
    fireEvent.click((await table()).getByRole("button", { name: "Apply CN/2026/00001" }));
    expect(await screen.findByRole("dialog", { name: "Apply CN/2026/00001" })).toBeInTheDocument();
  });

  it("issues and applies a governed note in one step", async () => {
    m.list.mockResolvedValue({ items: [{ ...NOTE, status: "approved" }], total: 1 });
    open();
    fireEvent.click((await table()).getByRole("button", { name: "Issue and apply CN/2026/00001" }));
    expect(m.issue).not.toHaveBeenCalled();                                            // it asks first
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Issue and apply" }));
    await waitFor(() => expect(m.issue).toHaveBeenCalledWith(7, { apply: true }));
  });
});
