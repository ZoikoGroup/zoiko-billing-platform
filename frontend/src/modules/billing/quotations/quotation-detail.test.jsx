import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";
import { axe } from "../../../test/a11y";

const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../../../service/billingService", () => ({
  quoteApi: {
    get: vi.fn(),
    listItems: vi.fn(() => Promise.resolve([])),
    convertToInvoice: vi.fn(),
    send: vi.fn(),
    accept: vi.fn(),
    reject: vi.fn(),
    cancel: vi.fn(),
    recalculate: vi.fn(),
    duplicate: vi.fn(),
    versions: vi.fn(() => Promise.resolve([])),
  },
  customerApi: {
    get: vi.fn(() => Promise.resolve({ id: 9, display_name: "Acme Corp" })),
  },
  contractApi: {
    list: vi.fn(() => Promise.resolve({ items: [] })),
    convertFromQuotation: vi.fn(),
  },
  settingsApi: {
    getConfig: vi.fn(() => Promise.resolve({ default_currency: "USD", auto_generate_invoice_number: false })),
  },
}));

import QuotationDetailPage from "./quotation-detail";
import { quoteApi, contractApi, settingsApi } from "../../../service/billingService";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";

const ACCEPTED_QUOTE = {
  id: 1, quote_number: "QUO-0001", status: "accepted", customer_id: 9,
  subtotal: 1000, tax_amount: 100, total_amount: 1100, currency: "USD",
};

function renderDetail() {
  return renderWithRouter(<QuotationDetailPage />, {
    routePath: "/billing/quotations/:id",
    initialEntries: ["/billing/quotations/1"],
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  quoteApi.get.mockResolvedValue(ACCEPTED_QUOTE);
  quoteApi.listItems.mockResolvedValue([]);
});

describe("QuotationDetailPage", () => {
  it("shows a loading state, then the quotation once loaded", async () => {
    renderDetail();
    expect(screen.getByText(/loading quotation details/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());
  });

  it("BUG-52: shows the invoice's real number, never its database id", async () => {
    quoteApi.get.mockResolvedValue({ ...ACCEPTED_QUOTE, status: "converted", customer_name: "Apex Technologies",
      converted_to_invoice_id: 108, converted_to_invoice_number: "INV-2026-00017" });
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "View Invoice INV-2026-00017" }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/invoices/108");
    expect(screen.getByRole("button", { name: "INV-2026-00017 →" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apex Technologies" })).toBeInTheDocument();
    expect(screen.queryByText(/#108/)).toBeNull();
  });

  it("has no accessibility violations once loaded (axe-core)", async () => {
    const { container } = renderDetail();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows an error state with retry when the quotation fails to load", async () => {
    quoteApi.get.mockRejectedValue({ message: "Quotation not found" });
    renderDetail();
    await waitFor(() => expect(screen.getByText("Quotation not found")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("converts an accepted quotation to an invoice and navigates to it", async () => {
    quoteApi.convertToInvoice.mockResolvedValue({ id: 501 });
    renderDetail();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /convert to invoice/i }));
    const dialog = screen.getByRole("dialog", { name: "Convert to Invoice" });

    const convertBtn = within(dialog).getByRole("button", { name: /^convert$/i });
    // invoice_number starts empty, so the confirm button starts disabled.
    expect(convertBtn).toBeDisabled();

    fireEvent.change(within(dialog).getByPlaceholderText("INV-0001"), { target: { value: "INV-9001" } });
    expect(convertBtn).not.toBeDisabled();

    fireEvent.click(convertBtn);

    await waitFor(() => expect(quoteApi.convertToInvoice).toHaveBeenCalledTimes(1));
    expect(quoteApi.convertToInvoice).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({ invoice_number: "INV-9001" })
    );
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith("/billing/invoices/501"));
  });

  it("does not offer Convert to Invoice for a quotation that isn't accepted", async () => {
    quoteApi.get.mockResolvedValue({ ...ACCEPTED_QUOTE, status: "draft" });
    renderDetail();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /convert to invoice/i })).not.toBeInTheDocument();
  });

  it("surfaces a backend rejection without navigating away", async () => {
    quoteApi.convertToInvoice.mockRejectedValue({ detail: "Quotation already converted" });
    renderDetail();
    await waitFor(() => expect(screen.getByText("QUO-0001")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /convert to invoice/i }));
    const dialog = screen.getByRole("dialog", { name: "Convert to Invoice" });
    fireEvent.change(within(dialog).getByPlaceholderText("INV-0001"), { target: { value: "INV-9002" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^convert$/i }));

    await waitFor(() => expect(screen.getByText("Quotation already converted")).toBeInTheDocument());
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});

describe("QuotationDetailPage dialogs (shared Modal)", () => {
  async function loadWith(status) {
    quoteApi.get.mockResolvedValue({ ...ACCEPTED_QUOTE, status });
    renderDetail();
    await screen.findByText("QUO-0001");
  }

  it("Reject Quotation: requires a reason, calls reject(id, reason) and closes", async () => {
    quoteApi.reject.mockResolvedValue({});
    await loadWith("sent");
    fireEvent.click(screen.getByRole("button", { name: /reject quotation/i }));
    const dialog = await screen.findByRole("dialog", { name: "Reject Quotation" });
    const rejectBtn = within(dialog).getByRole("button", { name: /^reject$/i });
    expect(rejectBtn).toBeDisabled();
    fireEvent.change(within(dialog).getByPlaceholderText("Reason for rejection..."), { target: { value: "  Too expensive " } });
    fireEvent.click(rejectBtn);
    await waitFor(() => expect(quoteApi.reject).toHaveBeenCalledWith("1", "Too expensive"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Reject Quotation" })).not.toBeInTheDocument());
  });

  it("Cancel Quotation (draft): calls cancel(id) and closes", async () => {
    quoteApi.cancel.mockResolvedValue({});
    await loadWith("draft");
    fireEvent.click(screen.getByRole("button", { name: /cancel quotation/i }));
    const dialog = await screen.findByRole("dialog", { name: "Cancel Quotation" });
    fireEvent.click(within(dialog).getByRole("button", { name: /^cancel quotation$/i }));
    await waitFor(() => expect(quoteApi.cancel).toHaveBeenCalledWith("1"));
    expect(quoteApi.cancel).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Cancel Quotation" })).not.toBeInTheDocument());
  });

  it("Convert to Contract: requires a start date, calls convertFromQuotation and closes", async () => {
    contractApi.convertFromQuotation.mockResolvedValue({ id: 77 });
    await loadWith("accepted");
    fireEvent.click(screen.getByRole("button", { name: /convert to contract/i }));
    const dialog = await screen.findByRole("dialog", { name: "Convert to Contract" });
    const createBtn = within(dialog).getByRole("button", { name: /create contract/i });
    const [startInput] = dialog.querySelectorAll('input[type="date"]');
    fireEvent.change(startInput, { target: { value: "" } });
    expect(createBtn).toBeDisabled();
    fireEvent.change(startInput, { target: { value: "2026-11-01" } });
    fireEvent.click(createBtn);
    await waitFor(() => expect(contractApi.convertFromQuotation).toHaveBeenCalledWith({
      quotation_id: "1", start_date: "2026-11-01", end_date: undefined, contract_name: undefined,
    }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Convert to Contract" })).not.toBeInTheDocument());
  });

  it("Convert to Invoice: closes after a successful convert", async () => {
    quoteApi.convertToInvoice.mockResolvedValue({ id: 501 });
    await loadWith("accepted");
    fireEvent.click(screen.getByRole("button", { name: /convert to invoice/i }));
    const dialog = await screen.findByRole("dialog", { name: "Convert to Invoice" });
    fireEvent.change(within(dialog).getByPlaceholderText("INV-0001"), { target: { value: "INV-9003" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^convert$/i }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Convert to Invoice" })).not.toBeInTheDocument());
  });
});

describe("QuotationDetailPage version history", () => {
  it("lists the saved earlier versions when Quotation Settings -> Version History is on", async () => {
    invalidateGlobalBillingConfig();
    settingsApi.getConfig.mockResolvedValue({ default_currency: "USD", quotation_extra_settings: { version_history: true } });
    quoteApi.versions.mockResolvedValue([
      { version_number: 2, reason: "item added", created_at: "2026-12-02T10:00:00Z", snapshot: { header: { subject: "Third", total_amount: "100.00", currency: "USD" }, items: [] } },
      { version_number: 1, reason: "quote edited", created_at: "2026-12-01T10:00:00Z", snapshot: { header: { subject: "Second", total_amount: "50.00", currency: "USD" }, items: [{}] } },
    ]);
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: /versions/i }));
    const panel = await screen.findByTestId("quote-versions");
    expect(within(panel).getByText("Version 2")).toBeInTheDocument();
    expect(within(panel).getByText(/Second · 1 line/)).toBeInTheDocument();
    expect(quoteApi.versions).toHaveBeenCalledWith("1");
    invalidateGlobalBillingConfig();
  });

  it("shows no Versions tab and does not ask for versions when the setting is off", async () => {
    invalidateGlobalBillingConfig();
    settingsApi.getConfig.mockResolvedValue({ default_currency: "USD" });
    renderDetail();
    await screen.findAllByText("QUO-0001", { exact: false });
    expect(screen.queryByRole("button", { name: /^versions$/i })).toBeNull();
    expect(quoteApi.versions).not.toHaveBeenCalled();
  });
});
