import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// 16 Dec 2026: a rejected refund shows why and what to do next, in the list the maker looks at.
if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};

const m = vi.hoisted(() => ({ refundList: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  refundApi: { list: (...a) => m.refundList(...a), getDashboardStats: () => Promise.resolve({}), listRefundableSources: () => Promise.resolve({}) },
  customerApi: { list: () => Promise.resolve({ items: [] }), get: () => Promise.resolve({}) },
  invoiceApi: { list: () => Promise.resolve({ items: [] }), get: () => Promise.resolve({}) },
  creditNoteApi: { list: () => Promise.resolve({ items: [] }) },
}));

import RefundsPage from "./refunds";

const row = (over) => ({ id: 1, refund_number: "RF-1", status: "rejected", amount: 50, currency: "USD", refund_source: "payment",
  customer_name: "Globex Corp", created_at: "2026-12-01T10:00:00Z", ...over });

beforeEach(() => { vi.clearAllMocks(); });

describe("Refunds list: rejected refunds", () => {
  it("shows the reason and the next step", async () => {
    m.refundList.mockResolvedValue({ items: [row({ cancellation_reason: "Duplicate request" }), row({ id: 2, refund_number: "RF-2", status: "pending_approval" })], total: 2 });
    render(<MemoryRouter><RefundsPage /></MemoryRouter>);
    const note = await screen.findByTestId("refund-rejected-1");
    expect(note).toHaveTextContent("Reason: Duplicate request.");
    expect(note).toHaveTextContent("Next: create a new refund request if it is still needed.");
    expect(screen.queryByTestId("refund-rejected-2")).not.toBeInTheDocument();
  });
});
