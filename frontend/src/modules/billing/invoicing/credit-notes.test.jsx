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

  it("without an invoice a governed company is told to choose one before anything is typed", async () => {
    m.flow.mockResolvedValue({ flow: "needs_invoice", message: REFUSAL });
    open("/billing/credit-notes?create=1");
    expect(await screen.findByTestId("needs-invoice")).toHaveTextContent(REFUSAL);
    expect(screen.queryByPlaceholderText("Reason for credit note")).not.toBeInTheDocument();
    expect(screen.queryByText(/tax type/i)).not.toBeInTheDocument();
  });
});

describe("the list", () => {
  it("asks an approver for a reason", async () => {
    m.role = "finance_approver";
    m.list.mockResolvedValue({ items: [NOTE], total: 1 });
    open();
    fireEvent.click((await screen.findAllByRole("button", { name: /^Approve credit note/ }))[0]);
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: "Amounts checked" } });
    fireEvent.click(dialog.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(m.approve).toHaveBeenCalledWith(7, "Amounts checked"));
  });

  it("issues and applies a governed note in one step", async () => {
    m.list.mockResolvedValue({ items: [{ ...NOTE, status: "approved" }], total: 1 });
    open();
    fireEvent.click((await screen.findAllByRole("button", { name: "Issue and apply credit note" }))[0]);
    await waitFor(() => expect(m.issue).toHaveBeenCalledWith(7, { apply: true }));
  });
});
