import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// Part 3 (next release): the screen's handling of the finalize race codes and the in-flight button.

vi.mock("../../../service/billingService", () => ({
  governedTaxApi: { invoiceSummary: vi.fn(() => Promise.resolve({ governed: false })), requestQuote: vi.fn() },
  invoiceApi: {
    get: vi.fn(), listItems: vi.fn(() => Promise.resolve([])), listStatusHistory: vi.fn(() => Promise.resolve([])),
    getTimeline: vi.fn(() => Promise.resolve({ entries: [] })), listCommunications: vi.fn(() => Promise.resolve([])),
    getPublicLink: vi.fn(() => Promise.resolve({})), finalize: vi.fn(),
  },
  auditApi: { list: vi.fn(() => Promise.resolve([])) },
  paymentApi: { create: vi.fn(), allocate: vi.fn() },
}));

import InvoiceDetailPage from "./invoice-detail";
import { invoiceApi } from "../../../service/billingService";

const DRAFT = { id: 7, invoice_number: "INV-0007", status: "draft", customer_id: 42, currency: "USD", revision: 3,
  issue_date: "2026-01-01", due_date: "2026-01-31", subtotal: 500, tax_amount: 0, total_amount: 500, balance_due: 500 };
const SENT = { ...DRAFT, status: "sent" };
const conflict = (code) => Object.assign(new Error(code), { code, status: 409, detail: "conflict" });

async function openAndConfirm() {
  renderWithRouter(<InvoiceDetailPage />, { routePath: "/billing/invoices/:id", initialEntries: ["/billing/invoices/7"] });
  await waitFor(() => expect(screen.getByRole("heading", { name: /INV-0007/ })).toBeInTheDocument());
  fireEvent.click(screen.getAllByRole("button", { name: /^Finalize$/ })[0]);
  fireEvent.click(await screen.findByRole("button", { name: "Issue invoice" }));
}

beforeEach(() => { vi.clearAllMocks(); invoiceApi.get.mockResolvedValue(DRAFT); });
afterEach(() => vi.useRealTimers());

describe("finalize on the invoice screen", () => {
  it("ALREADY_FINALIZED: reloads the invoice and says so as information, not as a warning", async () => {
    invoiceApi.finalize.mockRejectedValue(conflict("ALREADY_FINALIZED"));
    invoiceApi.get.mockResolvedValueOnce(DRAFT).mockResolvedValue(SENT);
    await openAndConfirm();
    const note = await screen.findByText("This invoice was just finalized.");
    expect(note.closest("[role]")).toHaveAttribute("role", "status");
    expect(note.closest("div[class*='border']").className).not.toMatch(/amber|red/);
    expect(invoiceApi.get.mock.calls.length).toBeGreaterThan(1);                       // it reloaded
    expect(screen.queryByText(/Failed to finalize/)).not.toBeInTheDocument();
  });

  it("FINALIZE_IN_PROGRESS: shows Finalizing…, looks again every 2 s up to 3 times, then reloads", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    invoiceApi.finalize.mockRejectedValue(conflict("FINALIZE_IN_PROGRESS"));
    await openAndConfirm();
    expect(await screen.findByText("Finalizing…")).toBeInTheDocument();
    const before = invoiceApi.get.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(invoiceApi.get.mock.calls.length).toBe(before + 1);                         // first look, still a draft
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(invoiceApi.get.mock.calls.length).toBeGreaterThanOrEqual(before + 3);        // three looks, then the reload
    await waitFor(() => expect(screen.getByText("This invoice was just finalized.")).toBeInTheDocument());
  });

  it("FINALIZE_IN_PROGRESS: stops looking as soon as the invoice is no longer a draft", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    invoiceApi.finalize.mockRejectedValue(conflict("FINALIZE_IN_PROGRESS"));
    await openAndConfirm();
    await screen.findByText("Finalizing…");
    invoiceApi.get.mockResolvedValue(SENT);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await waitFor(() => expect(screen.getByText("This invoice was just finalized.")).toBeInTheDocument());
    const calls = invoiceApi.get.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(invoiceApi.get.mock.calls.length).toBe(calls);                               // no further looks
  });

  it("the Finalize button is disabled while the request is in flight", async () => {
    let release;
    invoiceApi.finalize.mockReturnValue(new Promise((resolve) => { release = resolve; }));
    await openAndConfirm();
    await waitFor(() => screen.getAllByRole("button", { name: /Finalize/ }).forEach((b) => expect(b).toBeDisabled()));
    expect(invoiceApi.finalize).toHaveBeenCalledTimes(1);
    invoiceApi.get.mockResolvedValue(SENT);
    await act(async () => { release({}); });
  });

  it("any other error is still shown as a warning", async () => {
    invoiceApi.finalize.mockRejectedValue(Object.assign(new Error("x"), { code: "REVISION_CONFLICT", detail: "The invoice changed since you loaded it." }));
    await openAndConfirm();
    expect(await screen.findByText(/The invoice changed since you loaded it/)).toBeInTheDocument();
  });
});
