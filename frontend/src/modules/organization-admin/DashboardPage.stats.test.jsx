import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Organization Admin dashboard: the customer card and the Billing Admins tile
// say exactly what their numbers mean, and the page hosts the billing-activity
// panel and the Recent Customers table (each tested in its own file).

const m = vi.hoisted(() => ({ stats: vi.fn(), details: vi.fn(), insights: vi.fn(), customers: vi.fn() }));
vi.mock("../../context/AuthContext", () => ({
  useAuth: () => ({ user: { id: 1, first_name: "Asha", role: "org_admin", email: "a@acme.test" }, role: "org_admin" }),
}));
vi.mock("../../service/orgAdminService", () => ({
  getOrganizationDashboardStats: (...a) => m.stats(...a),
  getOrganizationDetails: (...a) => m.details(...a),
  getOrganizationDashboardInsights: (...a) => m.insights(...a),
}));
vi.mock("../../service/billingService", () => ({ customerApi: { list: (...a) => m.customers(...a) } }));
vi.mock("../../service/platformSelfServiceApi", () => ({
  getZoikoSubscriptionCached: () => Promise.resolve({ subscription: null }),
}));
vi.mock("../billing/utils/CurrencyContext", () => ({
  loadGlobalCurrency: () => Promise.resolve("USD"),
  getOrgBaseCurrency: () => "USD",
  isOrgCurrencyUnavailable: () => false,
}));
vi.mock("recharts", async () => {
  const Pass = ({ children }) => <div>{children}</div>;
  return { ResponsiveContainer: Pass, AreaChart: Pass, Area: Pass, BarChart: Pass, Bar: Pass, LineChart: Pass, Line: Pass,
    PieChart: Pass, Pie: Pass, Cell: Pass, XAxis: Pass, YAxis: Pass, CartesianGrid: Pass, Tooltip: Pass, Legend: Pass };
});

import DashboardPage from "./DashboardPage";

const STATS = {
  total_customers: 43, active_customers: 42, active_subscriptions: 9, open_invoices: 5, overdue_invoices: 2,
  outstanding_amount: 1500, revenue_this_month: 4200, billing_admins: 0, org_admins: 1, currency: "USD",
  recent_customers: [],
};
const EMPTY_INSIGHTS = {
  range: { date_from: "2026-11-17", date_to: "2026-12-16", granularity: "day" }, currency: "USD",
  kpis: { billed: 0, collected: 0, invoices_issued: 0, outstanding: 0, overdue_count: 0 },
  revenue_series: [], payment_series: [], invoice_status: [], customer_growth: [], activity: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  m.stats.mockResolvedValue(STATS);
  m.details.mockResolvedValue({ id: 1, name: "Acme", currency: "USD" });
  m.insights.mockResolvedValue(EMPTY_INSIGHTS);
  m.customers.mockResolvedValue({ items: [], total: 0 });
});
afterEach(() => cleanup());

describe("Organization Admin dashboard", () => {
  it("shows total and active customers from the server counts", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    const tile = (await screen.findByText("Customers")).closest("button, a, div[role], div");
    expect(await screen.findByText("42 active")).toBeInTheDocument();
    expect(tile).toBeTruthy();
    expect(screen.getByText("43")).toBeInTheDocument();
  });

  it("starts with four numbers that open their detail, and one main button (347)", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    await screen.findByText("42 active");
    for (const key of ["outstanding", "revenue", "overdue", "customers"]) expect(screen.getByTestId(`kpi-${key}`)).toBeInTheDocument();
    expect(screen.getAllByTestId(/^kpi-/)).toHaveLength(4);
    expect(screen.getByRole("link", { name: /create invoice/i })).toBeInTheDocument();
  });

  it("hosts the billing-activity panel and the customer table, and says so honestly when there are no customers", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    expect(await screen.findByTestId("dashboard-insights")).toBeInTheDocument();
    expect(await screen.findByText("No customers have been added yet.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /add customer/i }).length).toBeGreaterThan(0);
    expect(m.insights).toHaveBeenCalledTimes(1);
  });
});
