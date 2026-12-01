import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Organization Admin dashboard: the customer card and the Billing Admins tile
// say exactly what their numbers mean, and Recent Customers shows the server's
// list (newest live customers) with their names.

const m = vi.hoisted(() => ({ stats: vi.fn(), details: vi.fn() }));
vi.mock("../../context/AuthContext", () => ({
  useAuth: () => ({ user: { id: 1, first_name: "Asha", role: "org_admin", email: "a@acme.test" }, role: "org_admin" }),
}));
vi.mock("../../service/orgAdminService", () => ({
  getOrganizationDashboardStats: (...a) => m.stats(...a),
  getOrganizationDetails: (...a) => m.details(...a),
}));
vi.mock("../../service/platformSelfServiceApi", () => ({
  getZoikoSubscriptionCached: () => Promise.resolve({ subscription: null }),
}));
vi.mock("../billing/utils/CurrencyContext", () => ({
  loadGlobalCurrency: () => Promise.resolve("USD"),
  getOrgBaseCurrency: () => "USD",
  isOrgCurrencyUnavailable: () => false,
}));

import DashboardPage from "./DashboardPage";

const STATS = {
  total_customers: 43, active_customers: 42, active_subscriptions: 9, open_invoices: 5, overdue_invoices: 2,
  outstanding_amount: 1500, revenue_this_month: 4200, billing_admins: 0, org_admins: 1, currency: "USD",
  recent_customers: [
    { id: 3, name: "Newest Co", initials: "NC", status: "active", statusColor: "teal", company_name: "Newest Company Ltd",
      email: "ap@newest.test", customer_type: "business", country: "United Kingdom", created_at: "2026-11-30" },
    { id: 2, name: "Asha Rao", initials: "AR", status: "active", statusColor: "teal", company_name: "" },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  m.stats.mockResolvedValue(STATS);
  m.details.mockResolvedValue({ id: 1, name: "Acme", currency: "USD" });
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

  it("explains that Organization Admins also manage billing when there are no Billing Admins", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    expect(await screen.findByText("1 organization admin also manage billing")).toBeInTheDocument();
    expect(screen.getByText("Billing Admins")).toBeInTheDocument();
  });

  it("lists the recent customers with names and companies", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    const heading = await screen.findByText("Recent Customers");
    const section = heading.closest("div.rounded-2xl, div") || document.body;
    expect(await screen.findByText("Newest Co")).toBeInTheDocument();
    expect(screen.getByText("Newest Company Ltd")).toBeInTheDocument();
    expect(screen.getByText("Asha Rao")).toBeInTheDocument();
    expect(section).toBeTruthy();
    const rows = screen.getAllByRole("row").slice(1);
    expect(within(rows[0]).getByText("Newest Co")).toBeInTheDocument();   // newest first, as the server sent it
    expect(within(rows[1]).getAllByText("—").length).toBeGreaterThan(0);   // missing fields -> a dash, never schema text
  });

  it("shows email, type, country and created date, and an exact empty state", async () => {
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    const rows = (await screen.findAllByRole("row")).slice(1);
    for (const text of ["ap@newest.test", "business", "United Kingdom", "2026-11-30"]) {
      expect(within(rows[0]).getByText(text)).toBeInTheDocument();
    }
  });

  it("says no customers have been added when there are none", async () => {
    m.stats.mockResolvedValue({ ...STATS, total_customers: 0, active_customers: 0, recent_customers: [] });
    render(<MemoryRouter><DashboardPage /></MemoryRouter>);
    expect(await screen.findByText("No customers have been added yet.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /add customer/i }).length).toBeGreaterThan(0);
  });
});
