import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../../../service/billingService", () => ({
  governedTaxApi: { invoiceSummary: vi.fn(() => Promise.resolve({ governed: false })), requestQuote: vi.fn() },
  invoiceApi: {
    get: vi.fn(),
    listItems: vi.fn(() => Promise.resolve([])),
    listStatusHistory: vi.fn(() => Promise.resolve([])),
    getTimeline: vi.fn(() => Promise.resolve({ entries: [] })),
    listCommunications: vi.fn(() => Promise.resolve([])),
    create: vi.fn(),
    duplicate: vi.fn(),
    bulkSetItems: vi.fn(() => Promise.resolve({})),
  },
  auditApi: {
    list: vi.fn(() => Promise.resolve([])),
  },
  paymentApi: {
    create: vi.fn(),
    allocate: vi.fn(),
  },
}));

import InvoiceDetailPage from "./invoice-detail";
import { invoiceApi } from "../../../service/billingService";

const INVOICE = {
  id: 7, invoice_number: "INV-0007", status: "sent", customer_id: 42,
  currency: "USD", issue_date: "2026-01-01", due_date: "2026-01-31",
  subtotal: 500, tax_amount: 0, total_amount: 500, balance_due: 500,
};

function renderDetail() {
  return renderWithRouter(<InvoiceDetailPage />, {
    routePath: "/billing/invoices/:id",
    initialEntries: ["/billing/invoices/7"],
  });
}

async function openDuplicateModal() {
  renderDetail();
  await waitFor(() => expect(screen.getByRole("heading", { name: /INV-0007/ })).toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "Duplicate invoice" })); // aria-label on the trigger
  return screen.getByRole("dialog", { name: "Duplicate Invoice" });
}

beforeEach(() => {
  vi.clearAllMocks();
  invoiceApi.get.mockResolvedValue(INVOICE);
});

describe("InvoiceDetailPage — Duplicate Invoice", () => {
  it("shows the Subscription Limit Reached panel (not silence, not the raw key) when the monthly invoice limit is reached", async () => {
    invoiceApi.duplicate.mockRejectedValue(Object.assign(new Error("'billing.invoice.monthly_limit' limit (1000) exceeded."), {
      status: 403,
      code: "SUBSCRIPTION_LIMIT_REACHED",
      entity: "invoice",
      currentUsage: 1000,
      limit: 1000,
      remaining: 0,
      planName: "Professional",
    }));

    const dialog = await openDuplicateModal();
    fireEvent.click(within(dialog).getByRole("button", { name: "Duplicate Invoice" }));

    await waitFor(() => expect(within(dialog).getByText(/invoice limit reached/i)).toBeInTheDocument());
    expect(within(dialog).queryByText(/billing\.invoice\.monthly_limit/)).not.toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalledWith(expect.stringContaining("/billing/invoices/"), expect.anything());
    // The modal must stay open on failure — it used to close before the
    // request even resolved, silently swallowing this error entirely.
    expect(screen.getByRole("heading", { name: "Duplicate Invoice" })).toBeInTheDocument();
  });

  it("shows a plain error banner (not the limit panel) for a non-entitlement duplicate failure, and stays open", async () => {
    invoiceApi.duplicate.mockRejectedValue(new Error("Network error"));

    const dialog = await openDuplicateModal();
    fireEvent.click(within(dialog).getByRole("button", { name: "Duplicate Invoice" }));

    await waitFor(() => expect(within(dialog).getByText("Network error")).toBeInTheDocument());
    expect(within(dialog).queryByText(/limit reached/i)).not.toBeInTheDocument();
  });

  it("duplicates successfully and navigates to the new invoice", async () => {
    invoiceApi.duplicate.mockResolvedValue({ id: 8 });

    const dialog = await openDuplicateModal();
    fireEvent.click(within(dialog).getByRole("button", { name: "Duplicate Invoice" }));

    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith("/billing/invoices/8"));
    // BUG-12: one server call copies the invoice and its lines; the page no
    // longer creates an empty draft and re-sends the lines itself.
    expect(invoiceApi.duplicate).toHaveBeenCalledWith(7);
    expect(invoiceApi.create).not.toHaveBeenCalled();
    expect(invoiceApi.bulkSetItems).not.toHaveBeenCalled();
  });
});

describe("InvoiceDetailPage — Australian tax invoice warning", () => {
  it("shows what the tax invoice is missing, and nothing when the server sends no warning", async () => {
    const text = "Your company needs a valid ABN. You can still issue it.";
    invoiceApi.get.mockResolvedValue({ ...INVOICE, status: "draft", tax_invoice_warning: text });
    const { unmount } = renderDetail();
    expect(await screen.findByTestId("tax-invoice-warning")).toHaveTextContent(text);
    unmount();

    invoiceApi.get.mockResolvedValue({ ...INVOICE, tax_invoice_warning: null });
    renderDetail();
    await waitFor(() => expect(screen.getByRole("heading", { name: /INV-0007/ })).toBeInTheDocument());
    expect(screen.queryByTestId("tax-invoice-warning")).toBeNull();
  });
});

describe("InvoiceDetailPage — credited by credit notes (items 91, 92 and 96)", () => {
  const load = async (over) => {
    invoiceApi.get.mockResolvedValue({ ...INVOICE, currency: "GBP", total_amount: 120, balance_due: 0, status: "paid", governed_tax: true, ...over });
    renderDetail();
    await screen.findByRole("heading", { name: /INV-0007/ });
  };
  const CREDITS = [{ credit_note_id: 9, credit_note_number: "CN/2026/00001", amount: "120.00" }];

  it("a fully credited invoice says so, names the credit note, and offers no refund", async () => {
    await load({ fully_credited: true, credited_amount: "120.00", credits: CREDITS });
    expect(screen.getAllByText("Credited").length).toBeGreaterThan(0);
    expect(screen.getByTestId("invoice-credits")).toHaveTextContent(/Credited by CN\/2026\/00001: −.*120\.00 · Balance .*0\.00/);
    expect(screen.queryByRole("button", { name: /refund/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "CN/2026/00001" }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/credit-notes/9");
  });

  it("credit and debit notes start from the Quick actions; a manual-tax invoice has no debit note", async () => {
    await load({ status: "sent", balance_due: 120 });
    fireEvent.click(screen.getByRole("button", { name: "Create debit note for this invoice" }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/debit-notes?invoice_id=7");
    fireEvent.click(screen.getByRole("button", { name: /credit note/i }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/credit-notes?invoice_id=7");
  });

  it("no debit note button on a manual-tax invoice", async () => {
    await load({ status: "sent", balance_due: 120, governed_tax: false });
    expect(screen.queryByRole("button", { name: "Create debit note for this invoice" })).not.toBeInTheDocument();
  });
});
