import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// BUG-11: a paid invoice's hero card read "Amount Due ₹0.00". It now leads
// with what was paid; an open invoice still shows the amount due.

const m = vi.hoisted(() => ({ getView: vi.fn() }));
vi.mock("../service/billingService", () => ({
  publicInvoiceApi: { getView: (...a) => m.getView(...a), createCheckout: vi.fn() },
}));

import PublicInvoicePage from "./PublicInvoicePage";

const view = (extra) => ({
  invoice_number: "INV-2026-00022", status: "paid", currency: "INR",
  total_amount: "67200.00", balance_due: "0.00", paid_at: "2026-11-20T10:00:00Z", due_date: "2027-10-01", items: [],
  company: { name: "TATA" },
  payment: { payable: false, balance_due: "0.00", gateways: [], stripe: { configured: true } },
  ...extra,
});

const renderPage = () => render(
  <MemoryRouter initialEntries={["/invoice/tok"]}>
    <Routes><Route path="/invoice/:id" element={<PublicInvoicePage />} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("BUG-11 public invoice amount card", () => {
  it("shows Total Paid and the payment date on a paid invoice", async () => {
    m.getView.mockResolvedValue(view());
    renderPage();
    const card = await screen.findByTestId("amount-card");
    expect(within(card).getByText("Total Paid")).toBeInTheDocument();
    expect(within(card).getByText("₹67,200.00")).toBeInTheDocument();
    expect(within(card).getByText("Paid on Nov 20, 2026")).toBeInTheDocument();
    expect(within(card).queryByText("Amount Due")).toBeNull();
    expect(within(card).queryByText(/^Due /)).toBeNull();
  });

  it("still shows Amount Due on an unpaid invoice", async () => {
    m.getView.mockResolvedValue(view({ status: "sent", balance_due: "67200.00", paid_at: null,
      payment: { payable: true, balance_due: "67200.00", gateways: [], stripe: { configured: true } } }));
    renderPage();
    const card = await screen.findByTestId("amount-card");
    expect(within(card).getByText("Amount Due")).toBeInTheDocument();
    expect(within(card).getByText("₹67,200.00")).toBeInTheDocument();
    expect(within(card).getByText("Due Oct 1, 2027")).toBeInTheDocument();
  });
});
