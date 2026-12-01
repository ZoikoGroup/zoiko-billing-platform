import { describe, it, expect, vi, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// LTV = ARPU / monthly churn is undefined when nothing has churned: the page
// shows "—", never Infinity, NaN or a made-up figure.

const m = vi.hoisted(() => ({ list: vi.fn(), reporting: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  subscriptionApi: { list: (...a) => m.list(...a), getReporting: (...a) => m.reporting(...a) },
}));

import SubscriptionReportsPage from "./reports";

afterEach(() => cleanup());

describe("Subscription reports LTV", () => {
  it("shows — when churn is 0", async () => {
    m.list.mockResolvedValue({ items: [{ id: 1, status: "active", unit_price: 100, quantity: 1, created_at: "2026-11-01" }] });
    m.reporting.mockResolvedValue({
      reporting_currency: "USD", mrr: "100", arr: "1200", active_subscriptions: 1,
      churn_rate: 0, monthly_churn_rate: 0, arpu: 100, estimated_ltv: null, mrr_trend: [],
    });
    render(<MemoryRouter initialEntries={["/billing/subscriptions/reports?tab=mrr"]}><SubscriptionReportsPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByText(/LTV/i).length).toBeGreaterThan(0));
    const body = document.body.textContent;
    expect(body).not.toMatch(/Infinity|NaN/);
    const label = screen.getAllByText(/Estimated LTV|Est\. LTV|Avg LTV/)[0];
    expect(label.parentElement.textContent).toContain("—");
  });
});
