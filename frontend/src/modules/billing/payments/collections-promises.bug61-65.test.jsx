import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// BUG-61: Collections & Receivables shows the same "Collected" as the
// Payments page (it used to count only collection cases, so it read 0).
// BUG-65: the Promise to Pay list names the customer instead of "#202".

const api = vi.hoisted(() => ({
  listCases: vi.fn(), aging: vi.fn(), queue: vi.fn(), stats: vi.fn(),
  promises: vi.fn(), promiseStats: vi.fn(),
}));

vi.mock("../../../service/billingService", () => ({
  collectionApi: {
    listCases: (...a) => api.listCases(...a),
    getAgingBuckets: (...a) => api.aging(...a),
    getCollectionsQueue: (...a) => api.queue(...a),
    getDashboardStats: (...a) => api.stats(...a),
  },
  promiseToPayApi: {
    list: (...a) => api.promises(...a),
    getDashboardStats: (...a) => api.promiseStats(...a),
    create: vi.fn(), getTimeline: vi.fn(),
  },
  customerApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  invoiceApi: { list: vi.fn().mockResolvedValue({ items: [] }) },
  settingsApi: { get: () => Promise.resolve({}), getConfig: () => Promise.resolve({ base_currency: "INR" }) },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "INR" }) }));

import CollectionsReceivablesPage from "./collections-receivables";
import PromiseToPayPage from "./promise-to-pay";

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  api.listCases.mockResolvedValue({ items: [] });
  api.aging.mockResolvedValue({ buckets: [] });
  api.queue.mockResolvedValue([
    { invoice_id: 17, invoice_number: "INV-2026-00017", customer_name: "Apex Technologies Pvt Ltd", balance_due: 5000,
      currency: "INR", due_date: "2026-12-01", days_overdue: 15, has_open_case: false, case_id: null },
  ]);
  api.stats.mockResolvedValue({
    total_count: 0, open_count: 0, in_progress_count: 0, escalated_count: 0, resolved_count: 0,
    case_total_outstanding: 0, total_collected: 118000, real_total_outstanding: 5000, open_invoice_count: 1,
    real_overdue_amount: 5000, overdue_invoice_count: 1, avg_days_overdue: 15,
  });
  api.promises.mockResolvedValue({
    items: [{ id: 1, customer_id: 202, customer_name: "Apex Technologies Pvt Ltd", invoice_number: "INV-2026-00017",
      currency: "INR", promise_amount: "20000.00", promise_date: "2026-12-10", status: "fulfilled" }],
    total: 1,
  });
  api.promiseStats.mockResolvedValue({ pending_count: 0, overdue_count: 0, fulfilled_count: 1, broken_count: 0 });
});

describe("BUG-61 Collections & Receivables", () => {
  it("shows the org-wide Collected, Outstanding and Overdue even with no collection case", async () => {
    render(<MemoryRouter><CollectionsReceivablesPage /></MemoryRouter>);
    expect(await screen.findByText("Collected")).toBeInTheDocument();
    expect(screen.getByText("₹1.18L")).toBeInTheDocument();
    expect(screen.getByText("Cleared payments, all time")).toBeInTheDocument();
    expect(screen.getByText("1 open invoice")).toBeInTheDocument();
    expect(screen.getByText("1 invoice past due")).toBeInTheDocument();
    expect(screen.getByText("15d")).toBeInTheDocument();
    expect(screen.queryByText(/Based on the latest/)).toBeNull();
  });

  it("lists overdue invoices in the queue by number, name and amount", async () => {
    render(<MemoryRouter><CollectionsReceivablesPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("tab", { name: "Collections Queue" }));
    expect(await screen.findByRole("button", { name: "INV-2026-00017" })).toBeInTheDocument();
    expect(screen.getByText("Apex Technologies Pvt Ltd")).toBeInTheDocument();
    expect(screen.getByText("₹5,000.00")).toBeInTheDocument();
    expect(screen.getByText("No case yet")).toBeInTheDocument();
    expect(screen.queryByText(/undefined/)).toBeNull();
  });
});

describe("BUG-65 Promise to Pay", () => {
  it("shows the customer's name and invoice, not the customer id", async () => {
    render(<MemoryRouter><PromiseToPayPage /></MemoryRouter>);
    expect((await screen.findAllByText("Apex Technologies Pvt Ltd")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("INV-2026-00017").length).toBeGreaterThan(0);
    expect(screen.queryByText("#202")).toBeNull();
  });
});
