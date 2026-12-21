import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../service/api", () => ({ api: { get: vi.fn() } }));
import { api } from "../../../service/api";
import { DisputeDetail, DisputesList } from "./disputes";
import { financeApproverMayOpen } from "../../../config/roles";

const row = { id: 3, provider_dispute_id: "dp_123", status: "needs_response", reason: "fraudulent", amount: "55.000", currency: "GBP",
  evidence_due_by: "2027-01-05T00:00:00Z", outcome: null, closed_at: null, opened_at: "2026-12-01T00:00:00Z", fee: null, fee_recorded: false,
  payment: { id: 9, payment_number: "PAY-9" }, invoices: [{ id: 4, invoice_number: "INV-4" }] };

beforeEach(() => vi.clearAllMocks());

describe("Disputes (read only)", () => {
  it("lists provider id, status, amount, payment and evidence due date, with no action buttons but Open", async () => {
    api.get.mockResolvedValue({ items: [row], total: 1, page: 1, per_page: 20 });
    render(<MemoryRouter><DisputesList /></MemoryRouter>);
    expect(await screen.findByText("dp_123")).toBeInTheDocument();
    expect(screen.getByText("Needs response")).toBeInTheDocument();
    expect(screen.getByText("PAY-9")).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Open"]);
  });

  it("shows an empty state", async () => {
    api.get.mockResolvedValue({ items: [], total: 0, page: 1, per_page: 20 });
    render(<MemoryRouter><DisputesList /></MemoryRouter>);
    expect(await screen.findByText("No disputes.")).toBeInTheDocument();
  });

  it("detail shows fee as not recorded, the outcome and links to the payment and invoice", async () => {
    api.get.mockResolvedValue({ ...row, status: "lost", outcome: "lost", closed_at: "2027-01-06T00:00:00Z" });
    render(<MemoryRouter initialEntries={["/billing/disputes/3"]}><Routes><Route path="/billing/disputes/:id" element={<DisputeDetail />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("Not recorded")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "PAY-9" })).toHaveAttribute("href", "/billing/payments/9");
    expect(screen.getByRole("link", { name: "INV-4" })).toHaveAttribute("href", "/billing/invoices/4");
    expect(screen.getAllByText("Lost").length).toBeGreaterThan(0);
  });

  it("shows the server's refusal", async () => {
    api.get.mockRejectedValue(new Error("Only an Org Admin, a Finance Approver or a Billing Admin can see disputes."));
    render(<MemoryRouter><DisputesList /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Only an Org Admin");
  });

  it("a Finance Approver may open the disputes screens", () => {
    expect(financeApproverMayOpen("/billing/disputes")).toBe(true);
    expect(financeApproverMayOpen("/billing/disputes/3")).toBe(true);
  });
});
