import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// 28 December 2026: items 59 (what waits), 60 (no maker actions), 61 (one rounding, periods) and 62 (recent activity) on the dashboard.

if (typeof global.ResizeObserver === "undefined") global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };

const h = vi.hoisted(() => ({ caps: {}, range: "last_30_days", audit: null }));
vi.mock("../../../hooks/useCapabilities", () => ({ default: () => ({ can: (n) => h.caps[n] === true }) }));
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
    collectionApi: { getAgingBuckets: none, getDashboardStats: () => Promise.resolve({ overdue_collected: { this_month: 4.8, last_month: 3.1 } }) }, auditApi: { list: (...a) => h.audit(...a) }, settingsApi: { getHealth: () => Promise.resolve(null) },
  };
});
vi.mock("../utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "", useCurrency: () => ({ baseCurrency: "INR", currencySymbol: "₹", formatCurrency: (v) => `₹${v}` }) }));
vi.mock("../utils/DateRangeContext", async (o) => ({ ...(await o()), useBillingDateRange: () => ({ range: h.range, setRange() {}, customStart: "", customEnd: "",
  applyCustomRange() {}, reset() {}, dateRange: h.range === "custom" ? { date_from: "2026-12-01", date_to: "2026-12-28" } : {} }) }));

import { listApprovalHistory, listApprovals } from "../../../service/approvalsService";
import { getMyWork } from "../../../service/myWorkService";
import Dashboard from "./dashboard";

const FA = { "approvals.view": true, "approvals.decide": true, "invoice.read": true, "customer.read": true };
const ADMIN = { "approvals.view": true, "billing_document.write": true, "audit_log.read": true };
const ask = (n, over = {}) => ({ key: `refund:${n}`, id: n, title: `Refund R-${n}`, created_by: "Mia Maker", created_at: `2026-12-28T0${n}:00:00Z`, can_decide: true, ...over });
const INBOX = { items: [ask(1), ask(2), ask(3, { can_decide: false })], waiting_for_zoiko: { count: 2, link: "/z", items: [
  { key: "activation:1", title: "Tax activation request", created_by: "Nora Lind", created_at: "2026-12-28T08:00:00Z" },
  { key: "regime_change:2", title: "Tax regime change", created_by: "Nora Lind", created_at: "2026-12-28T07:00:00Z" }] } };

class SeenIO { constructor(cb) { this.cb = cb; } observe(node) { this.cb([{ target: node, isIntersecting: true }]); } unobserve() {} disconnect() {} }
const mount = async () => {
  render(<MemoryRouter><Dashboard /></MemoryRouter>);
  await screen.findByText("Total Revenue");
  await act(async () => {});
};
const card = (label) => screen.getByRole("button", { name: new RegExp(`^${label}`) });

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("IntersectionObserver", SeenIO);
  h.caps = FA; h.range = "last_30_days";
  listApprovals.mockResolvedValue(INBOX);
  getMyWork.mockResolvedValue({ waiting: [], others: [], decided: [], figures: { waiting: 2, oldest: new Date(Date.now() - 3 * 86400000).toISOString(), approved_this_month: 5, open_exceptions: 1,
    value_this_month: [{ type: "credit_note", amounts: [{ currency: "GBP", amount: "100.00" }, { currency: "USD", amount: "20.00" }] }, { type: "refund", amounts: [{ currency: "GBP", amount: "50.00" }] }, { type: "write_off", amounts: [] }] } });
  listApprovalHistory.mockResolvedValue({ items: [{ key: "credit_note:9", title: "Credit note CN-9", status: "approved", decided_by: "Fay Approver", decided_at: "2026-12-28T09:30:00Z" }] });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("item 59", () => {
  it("the top row is the Finance Approver's own: what waits and for how long, approved and valued this month, tax exceptions (item 302)", async () => {
    await mount();
    const mine = await screen.findByRole("button", { name: "Waiting for you: 2. Open My work" });
    expect(screen.getAllByRole("button").filter((b) => b.className.includes("kpi-card"))[0]).toBe(mine);
    expect(mine).toHaveTextContent("The oldest has waited 3 days");
    expect(screen.getByTestId("approved-this-month")).toHaveTextContent("5");
    expect(screen.getByTestId("value-this-month")).toHaveTextContent("£150.00 + $20.00");       // two currencies are never added together
    expect(screen.getByTestId("value-this-month")).toHaveTextContent("Credits £100.00 + $20.00 · Refunds £50.00");
    expect(screen.getByTestId("open-exceptions")).toHaveTextContent("1");
    const row = screen.getByTestId("approver-row");
    expect(row.compareDocumentPosition(screen.getByText("Total Revenue")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("an error in the row says so and can be tried again", async () => {
    getMyWork.mockRejectedValueOnce(new Error("down"));
    await mount();
    expect(await screen.findByText(/Your approvals could not be loaded/)).toBeInTheDocument();
    await act(async () => { screen.getByRole("button", { name: "Retry" }).click(); });
    expect(await screen.findByTestId("approver-row")).toBeInTheDocument();
  });

  it("an org admin with nothing waiting does not get the card", async () => {
    h.caps = ADMIN;
    listApprovals.mockResolvedValue({ items: [ask(1, { can_decide: false })], waiting_for_zoiko: { count: 0, items: [] } });
    await mount();
    await waitFor(() => expect(listApprovals).toHaveBeenCalled());
    expect(screen.queryByTestId("approvals-waiting")).toBeNull();
  });
});

describe("item 60", () => {
  it("a Finance Approver is offered approvals, not maker actions", async () => {
    await mount();
    expect(screen.queryByRole("button", { name: /create invoice/i })).toBeNull();
    for (const maker of ["Add Customer", "New Subscription", "New Contract", "Add Product", "Record Payment", "Send Quote"]) expect(screen.queryByText(maker)).toBeNull();
    expect(screen.getAllByText("Review approvals").length).toBeGreaterThan(0);
    expect(screen.getByText("View Reports")).toBeInTheDocument();
  });

  it("someone who can create invoices keeps the button", async () => {
    h.caps = ADMIN;
    await mount();
    expect(screen.getByRole("button", { name: "Create invoice" })).toBeInTheDocument();
    expect(screen.getByText("Send Quote")).toBeInTheDocument();
  });
});

describe("item 61", () => {
  it("the insight says what changed, over which period, and opens the detail (353)", async () => {
    await mount();
    expect(await screen.findByRole("link", { name: "4.8% of overdue invoices collected so far this month (up from 3.1% last month)" })).toHaveAttribute("href", "/billing/invoices?status=overdue");
  });

  it("the collection rate has one decimal on its card", async () => {
    await mount();
    await screen.findAllByText(/58\.6%/);
    expect(card("Collection Rate")).toHaveTextContent("58.6%");
    expect(document.body.textContent).not.toMatch(/59%|needs attention/);
  });

  it("each card says its period, and an abbreviated amount has the full one on hover and for a screen reader", async () => {
    await mount();
    expect(within(card("Total Revenue")).getByTestId("kpi-period")).toHaveTextContent("Last 30 days");
    expect(within(card("Outstanding")).getByTestId("kpi-period")).toHaveTextContent("All open invoices");
    const revenue = within(card("Total Revenue")).getByText("₹5.8K");
    expect(revenue).toHaveAttribute("aria-hidden", "true");
    expect(revenue.parentElement.title).toMatch(/5,800\.00/);
    expect(card("Total Revenue").getAttribute("aria-label")).toMatch(/^Total Revenue, Last 30 days: .*5,800\.00/);
  });

  it("a custom range is written out", async () => {
    h.range = "custom";
    await mount();
    expect(within(card("Total Revenue")).getByTestId("kpi-period")).toHaveTextContent("1 Dec 2026 to 28 Dec 2026");
  });
});

describe("item 62", () => {
  it("a Finance Approver sees requests and decisions, newest first, and the audit log is not asked for", async () => {
    await mount();
    const newest = await screen.findByText("Credit note CN-9: approved");
    const rows = within(newest.closest("table") || newest.closest("[role=region]") || document.body);
    expect(rows.getByText("Tax activation request: waiting for Zoiko")).toBeInTheDocument();
    expect(rows.getByText("Refund R-1: waiting for a decision")).toBeInTheDocument();
    const text = document.body.textContent;
    expect(text.indexOf("Credit note CN-9: approved")).toBeLessThan(text.indexOf("Tax activation request: waiting for Zoiko"));
    expect(h.audit).not.toHaveBeenCalled();
  });

  it("an empty list says what will appear", async () => {
    listApprovals.mockResolvedValue({ items: [], waiting_for_zoiko: { count: 0, items: [] } });
    listApprovalHistory.mockResolvedValue({ items: [] });
    await mount();
    expect(await screen.findByText("You'll see approvals and requests here.")).toBeInTheDocument();
  });
});
