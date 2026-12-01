import { describe, it, expect, vi, afterEach } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// The Subscription dashboard counts come from the server aggregate over every
// subscription (reporting.status_counts / renewals / plan mix), not from the
// 200-row list it also loads for the tables.

const m = vi.hoisted(() => ({ list: vi.fn(), plans: vi.fn(), reporting: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  subscriptionApi: {
    list: (...a) => m.list(...a),
    listPlans: (...a) => m.plans(...a),
    getReporting: (...a) => m.reporting(...a),
  },
}));

import SubscriptionDashboardPage from "./dashboard";

afterEach(() => cleanup());

describe("Subscription dashboard uses server counts", () => {
  it("shows the full-dataset totals and asks for them with the date range", async () => {
    m.list.mockResolvedValue({ items: [{ id: 1, status: "active", plan_id: 1, created_at: "2026-01-01" }] });
    m.plans.mockResolvedValue({ items: [] });
    m.reporting.mockResolvedValue({
      reporting_currency: "USD", mrr: "1000", arr: "12000", active_subscriptions: 450,
      status_counts: { active: 450, paused: 20, past_due: 5, cancelled: 25, expired: 0, total: 500 },
      renewals_due_30d: 37, churn_rate: 5, plan_distribution: [{ plan_name: "Pro", count: 500 }],
    });
    render(<MemoryRouter><SubscriptionDashboardPage /></MemoryRouter>);

    await waitFor(() => expect(screen.getByText("500")).toBeInTheDocument());
    expect(screen.getByText("450")).toBeInTheDocument();
    expect(screen.getByText("37")).toBeInTheDocument();
    expect(m.reporting).toHaveBeenCalledWith(expect.objectContaining({ date_from: expect.anything() }));
  });
});
