import { act, cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Item 379: Zoiko's own system health is for Zoiko staff. A company role does not ask for it and does not see it.

if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };

const h = vi.hoisted(() => ({ role: "org_admin", range: "last_30_days", audit: null, health: null }));
vi.mock("../../../hooks/useCapabilities", () => ({ default: () => ({ can: () => true, role: h.role }) }));
vi.mock("../../../service/approvalsService", () => ({ listApprovals: vi.fn(), listApprovalHistory: vi.fn(), APPROVALS_CHANGED: "zoiko:approvals-changed" }));
vi.mock("../../../service/myWorkService", () => ({ getMyWork: vi.fn() }));
vi.mock("../../../service/billingService", () => {
  const none = () => Promise.resolve({ items: [] });
  const full = { kpis: { total_revenue: 5800, collections: 3398.8, outstanding_amount: 8890, overdue_amount: 0, paid_amount: 3398.8, total_invoices: 4, monthly_growth: 0 }, monthly_revenue: [], invoice_summary: {} };
  h.audit = vi.fn(none);
  return {
    dashboardApi: { getFull: () => Promise.resolve(full), getPaymentTrend: () => Promise.resolve({ payment_trend: [] }), getMonthlyRevenue: () => Promise.resolve({ monthly_revenue: [] }) },
    invoiceApi: { list: none }, paymentApi: { list: none, getTotalCollected: vi.fn() }, customerApi: { list: none },
    subscriptionApi: { listActive: none, getReporting: () => Promise.resolve(null) }, contractApi: { listActive: none, listExpiring: none },
    collectionApi: { getAgingBuckets: none, getDashboardStats: () => Promise.resolve({ overdue_collected: { this_month: 4.8, last_month: 3.1 } }) }, auditApi: { list: (...a) => h.audit(...a) }, settingsApi: { getHealth: (...a) => h.health(...a)},
  };
});
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "INR", currencySymbol: "₹", formatCurrency: (v) => `₹${v}` }) }));
vi.mock("../utils/DateRangeContext", async (o) => ({ ...(await o()), useBillingDateRange: () => ({ range: h.range, setRange() {}, customStart: "", customEnd: "",
  applyCustomRange() {}, reset() {}, dateRange: h.range === "custom" ? { date_from: "2026-12-01", date_to: "2026-12-28" } : {} }) }));

import { listApprovalHistory, listApprovals } from "../../../service/approvalsService";
import { getMyWork } from "../../../service/myWorkService";
import Dashboard from "./dashboard";

class SeenIO { constructor(cb) { this.cb = cb; } observe(node) { this.cb([{ target: node, isIntersecting: true }]); } unobserve() {} disconnect() {} }
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("IntersectionObserver", SeenIO);
  h.health = vi.fn(() => Promise.resolve({ overall_status: "degraded", readiness_score: 80, components: [{ name: "smtp_configuration", status: "degraded", message: "SMTP is not reachable" }] }));
  listApprovals.mockResolvedValue({ items: [] });
  listApprovalHistory.mockResolvedValue({ items: [] });
  getMyWork.mockResolvedValue({ waiting: [], others: [], decided: [], figures: {} });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const mount = async () => { render(<MemoryRouter><Dashboard /></MemoryRouter>); await screen.findByText("Total Revenue"); await act(async () => {}); };

describe("item 379", () => {
  it.each(["org_admin", "billing_admin", "finance_approver", "auditor"])("%s: not asked for, not shown", async (role) => {
    h.role = role;
    await mount();
    expect(h.health).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toMatch(/System Health|system component|health check/i);
  });

  it("Super Admin still sees the card and the message", async () => {
    h.role = "super_admin";
    await mount();
    expect(await screen.findByText("System Health")).toBeInTheDocument();
    expect(await screen.findByText(/1 system component need/)).toBeInTheDocument();
  });
});
