import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, fireEvent, within, waitFor } from "@testing-library/react";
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
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "INR" }) }));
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
    expect(screen.getAllByText("3").length).toBeGreaterThan(0); // inactive customers counted
  });

  it("status breakdown, monthly new customers and invoice health come from the KPI payload", async () => {
    m.kpi.mockResolvedValue({
      total_customers: 3, total_revenue: 1000, outstanding_balance: 300, overdue_amount: 100,
      customers_by_status: { active: 2, inactive: 1 }, paid_invoices: 4, open_invoices: 3, overdue_invoices: 1,
      new_customers_by_month: [{ month: "2026-11", count: 1 }, { month: "2026-12", count: 2 }],
      revenue_by_customer: [{ customer_id: 7, customer_name: "Acme", revenue: 800, invoice_count: 2 }],
    });
    render(<MemoryRouter><CustomerReportsPage /></MemoryRouter>);
    expect(await screen.findByText(/3 added/)).toBeInTheDocument();
    const status = screen.getByText("Customer status").closest("section");
    expect(within(status).getByRole("link", { name: /Active.*2/ })).toHaveAttribute("href", "/billing/customers?status=active");
    expect(screen.getByRole("link", { name: /Not yet due/ })).toHaveTextContent("2");   // 3 open - 1 overdue
    expect(screen.getByText("80%")).toBeInTheDocument();                                 // top-customer concentration
  });

  it("only three report tabs remain; top customers rank and link, receivables show aging", async () => {
    m.kpi.mockResolvedValue({
      total_customers: 2, total_revenue: 1000, outstanding_balance: 300, overdue_amount: 0,
      customers_by_status: { active: 2 }, open_invoices: 1, overdue_invoices: 0,
      revenue_by_customer: [{ customer_id: 7, customer_name: "Acme", revenue: 800, invoice_count: 2 }, { customer_id: 8, customer_name: "Globex", revenue: 200, invoice_count: 1 }],
      outstanding_by_customer: [{ customer_id: 8, customer_name: "Globex", outstanding: 300 }],
    });
    render(<MemoryRouter><CustomerReportsPage /></MemoryRouter>);
    // Tabs carry a count badge (ranked customers / customers owing) after the label. The badges only appear once the
    // KPI payload has loaded, while the tabs render immediately, so wait for them instead of reading the tabs at once
    // (reading at once passed locally and failed on the slower CI runner).
    await waitFor(() => {
      expect(screen.getAllByRole("tab").map((t) => t.textContent.trim())).toEqual(["Overview", "Top customers2", "Receivables1"]);
    });
    fireEvent.click(screen.getByRole("tab", { name: /Top customers/ }));
    const acme = await screen.findByRole("link", { name: /Acme/ });
    expect(acme).toHaveAttribute("href", "/billing/customers/7");
    fireEvent.click(screen.getByRole("tab", { name: /Receivables/ }));
    expect(await screen.findByText("Customers with a balance")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Globex/ })).toHaveAttribute("href", "/billing/customers/8");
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
    expect((await screen.findAllByText("60.0%")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("No cost data").length).toBeGreaterThan(0);
    expect(screen.getByText("(inactive)")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/cost price/i);
  });

  it("without any cost price, cost columns are left out and the page explains how to add them", async () => {
    m.profit.mockResolvedValue([
      { customer_id: 2, customer_name: "Old Co", customer_status: "active", invoice_count: 1, revenue: 1770, net_revenue: 1500,
        cost: null, costed_revenue: 0, gross_profit: null, margin_pct: null, cost_coverage_pct: 0 },
    ]);
    render(<MemoryRouter><CustomerProfitabilityReport /></MemoryRouter>);
    expect(await screen.findByText("Add cost prices to see profit and margin")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Set cost prices/ })).toHaveAttribute("href", "/billing/products");
    const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(headers.some((h) => /^Cost/.test(h))).toBe(false);
    expect(headers.some((h) => /Gross profit/.test(h))).toBe(false);
  });
});
