import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Products -> Reports: subscription status, churn and growth come from the
// full-dataset summary, and an empty period shows "—" instead of 0.0%.

const m = vi.hoisted(() => ({ summary: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  productApi: {
    list: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    getCatalogSummary: vi.fn().mockResolvedValue({ products: { active: 0, inactive: 0, archived: 0, total: 0 } }),
    getRevenueByProduct: vi.fn().mockResolvedValue([]),
    listCategories: vi.fn().mockResolvedValue([]),
    listUsageBillable: vi.fn().mockResolvedValue([]),
  },
  subscriptionApi: { list: vi.fn().mockResolvedValue({ items: [], total: 0 }), summary: (...a) => m.summary(...a) },
  dashboardApi: { getMonthlyRevenue: vi.fn().mockResolvedValue([]) },
}));
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "",
  useCurrency: () => ({ formatCurrency: (v) => `₹${v}`, baseCurrency: "INR" }),
}));
if (typeof HTMLElement !== "undefined") HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };

import ProductReportsPage from "./reports";

afterEach(() => cleanup());
beforeEach(() => vi.clearAllMocks());

async function openUtilization() {
  render(<MemoryRouter><ProductReportsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: /Utilization/ }));
}

describe("Product Reports - subscription analytics", () => {
  it("shows churn and retention from the full-dataset summary", async () => {
    m.summary.mockResolvedValue({ total: 250, active_count: 175, churned_count: 75, cancelled_count: 60, expired_count: 15,
      churn_rate: 30, retention_rate: 70, monthly: [{ month: "2026-11", added: 40, churned: 10 }] });
    await openUtilization();
    expect(await screen.findByText("30.0%")).toBeInTheDocument();       // not capped at the first 100 rows
    expect(screen.getByText("70.0%")).toBeInTheDocument();
    expect(screen.getByText("250")).toBeInTheDocument();
  });

  it("shows — rather than 0.0% when there are no subscriptions", async () => {
    m.summary.mockResolvedValue({ total: 0, churn_rate: null, retention_rate: null, monthly: [] });
    await openUtilization();
    await waitFor(() => expect(screen.getByText("Churn Rate")).toBeInTheDocument());
    expect(screen.queryByText("0.0%")).not.toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
  });
});
