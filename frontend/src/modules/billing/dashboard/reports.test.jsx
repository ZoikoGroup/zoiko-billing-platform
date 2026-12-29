import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Reports: totals come from server aggregates, records show their real
// status (no invented "Completed"/"Active"), and nothing is charted from a
// 10-row sample.

const m = vi.hoisted(() => ({}));
vi.mock("../../../service/billingService", () => ({
  dashboardApi: {
    getMonthlyRevenue: () => Promise.resolve([{ key: "2026-11", period: "Nov 2026", revenue: 1000, collected: 600 }]),
    getPaymentTrend: () => Promise.resolve({ payment_trend: [{ period: "Nov 2026", amount: 600, count: 3 }] }),
  },
  invoiceApi: {
    getEnterpriseDashboard: () => Promise.resolve({ total_invoices: 4, total_amount: 1000, collected_amount: 600, status_counts: { paid: 2, overdue: 1, draft: 1 } }),
    list: () => Promise.resolve([{ id: 1, invoice_number: "INV-2026-00001", customer_name: "Acme", total_amount: 250, status: "overdue" }]),
  },
  paymentApi: { list: () => Promise.resolve([{ id: 7, payment_number: "PAY-7", customer_name: "Acme", amount: 200 }]) },
  taxApi: { getSummary: () => Promise.resolve({ total_tax: 90, total_records: 2, breakdown_by_type: { gst: 90 } }) },
  subscriptionApi: {
    getReporting: () => Promise.resolve({ mrr: 300, arr: 3600, churn_rate: 10, status_counts: { active: 3, cancelled: 1, total: 4 }, plan_distribution: [{ plan_name: "Pro", count: 3 }] }),
    list: () => Promise.resolve([{ id: 3, customer_name: "Acme", plan_name: "Pro" }]),
  },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "USD" }) }));
vi.mock("recharts", async (orig) => {
  const actual = await orig();
  return { ...actual, ResponsiveContainer: ({ children }) => <div style={{ width: 800, height: 300 }}>{children}</div> };
});

import ReportsPage from "./reports";

beforeEach(() => { vi.clearAllMocks(); });
afterEach(() => cleanup());

const open = async () => {
  render(<MemoryRouter><ReportsPage /></MemoryRouter>);
  await screen.findByRole("tablist", { name: "Report" });
};

describe("Reports page", () => {
  it("revenue shows billed, collected and the collection rate from the monthly series", async () => {
    await open();
    expect(screen.getByText("60.0%", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /revenue forecast/i })).toHaveAttribute("href", "/billing/reports/forecast");
  });

  it("invoices list the real status and link to the full list", async () => {
    await open();
    fireEvent.click(screen.getByRole("tab", { name: /invoices/i }));
    expect(await screen.findByText("INV-2026-00001")).toBeInTheDocument();
    expect(screen.getAllByText("Overdue").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /all invoices/i })).toHaveAttribute("href", "/billing/invoices");
  });

  it("payments have no method breakdown built from the latest rows and no invented status", async () => {
    await open();
    fireEvent.click(screen.getByRole("tab", { name: /payments/i }));
    expect(await screen.findByText("PAY-7")).toBeInTheDocument();
    expect(screen.queryByText(/latest 10\)/i)).toBeNull();
    expect(screen.queryByText("Completed")).toBeNull();
  });

  it("subscriptions use the server's MRR, churn and plan mix", async () => {
    await open();
    fireEvent.click(screen.getByRole("tab", { name: /subscriptions/i }));
    expect(await screen.findByText("10.0%")).toBeInTheDocument();
    const panel = screen.getByText("Plan mix").closest("section");
    expect(within(panel).getByText("Cancelled")).toBeInTheDocument();
    expect(screen.queryByText("Active", { selector: "td span" })).toBeNull();    // the row had no status: shown as —
  });
});
