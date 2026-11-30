import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Customer Reports used to add up a 100-row page of invoices in the browser
// (paid-only "revenue", full totals as "outstanding") over active customers
// only. It now shows the canonical customer KPIs.

const m = vi.hoisted(() => ({ kpi: vi.fn(), list: vi.fn(), profit: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  customerApi: { getKPI: (...a) => m.kpi(...a), list: (...a) => m.list(...a), getProfitability: (...a) => m.profit(...a) },
  collectionApi: { getAgingBuckets: () => Promise.resolve({ buckets: [] }) },
  dashboardApi: { getMonthlyRevenue: () => Promise.resolve({ monthly_revenue: [] }) },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/CurrencyContext", () => ({ useCurrency: () => ({ baseCurrency: "INR" }) }));
if (typeof window !== "undefined" && !window.ResizeObserver) {
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
}

import CustomerReportsPage from "./reports";
import CustomerProfitabilityReport from "./profitability-report";
import { formatCurrency } from "../../../utils/locale";

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue({ items: [], total: 0 });
});
afterEach(() => cleanup());

describe("Customer Reports", () => {
  it("shows canonical billed revenue, outstanding and all-status customer counts", async () => {
    m.kpi.mockResolvedValue({
      total_customers: 3, total_revenue: 5800, outstanding_balance: 4170,
      customers_by_status: { active: 2, inactive: 1 }, paid_invoices: 1, open_invoices: 2, overdue_invoices: 1,
      revenue_by_customer: [],
    });
    render(<MemoryRouter><CustomerReportsPage /></MemoryRouter>);
    expect(await screen.findByText(formatCurrency(5800, "INR"))).toBeInTheDocument();
    expect(screen.getByText(formatCurrency(4170, "INR"))).toBeInTheDocument();
    expect(screen.getByText("Billed Revenue")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument(); // inactive customers counted
  });
});

describe("Customer Profitability", () => {
  it("shows real margins and 'No cost data' instead of an estimated margin", async () => {
    m.profit.mockResolvedValue([
      { customer_id: 1, customer_name: "TCS", customer_status: "active", invoice_count: 2, revenue: 3000, net_revenue: 2500,
        cost: 1000, costed_revenue: 2500, gross_profit: 1500, margin_pct: 60, cost_coverage_pct: 100 },
      { customer_id: 2, customer_name: "Old Co", customer_status: "inactive", invoice_count: 1, revenue: 1770, net_revenue: 1500,
        cost: null, costed_revenue: 0, gross_profit: null, margin_pct: null, cost_coverage_pct: 0 },
    ]);
    render(<MemoryRouter><CustomerProfitabilityReport /></MemoryRouter>);
    expect(await screen.findByText("60.0%")).toBeInTheDocument();
    expect(screen.getAllByText("No cost data").length).toBeGreaterThan(0);
    expect(screen.getByText("(inactive)")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/cost price/i);
  });
});
