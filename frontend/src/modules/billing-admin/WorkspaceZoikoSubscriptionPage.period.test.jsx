import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import WorkspaceZoikoSubscriptionPage from "./WorkspaceZoikoSubscriptionPage";
import { platformSelfServiceApi } from "../../service/platformSelfServiceApi";

// Zoiko Subscription page: period dates, invoices (total AND balance) and
// payments (with date) shown truthfully; complimentary and missing-date
// states explained; and ONE message about changing plans: the self-serve
// Upgrade / Downgrade buttons (no "contact your representative" sentence
// contradicting them).

vi.mock("../../context/AuthContext", () => ({
  useAuth: () => ({ user: { id: 1, first_name: "Alex", role: "org_admin", email: "a@acme.test" }, role: "org_admin" }),
}));
vi.mock("../../service/platformSelfServiceApi", () => {
  const api = {
    getZoikoSubscription: vi.fn(), getWorkspaceUsage: vi.fn(), getPlanLimits: vi.fn(),
    getAvailablePlans: vi.fn(), previewPlanChange: vi.fn(), commitPlanChange: vi.fn(), cancelPlanChange: vi.fn(),
    startTrial: vi.fn(), convertTrialToPaid: vi.fn(),
  };
  return {
    platformSelfServiceApi: api,
    getZoikoSubscriptionCached: (...a) => api.getZoikoSubscription(...a),
    invalidateZoikoSubscriptionCache: vi.fn(),
  };
});
vi.mock("react-router-dom", async () => ({ ...(await vi.importActual("react-router-dom")), useNavigate: () => vi.fn() }));

const PLANS = [
  { id: 1, plan_code: "essentials", plan_name: "Essentials", price_amount: "49", currency: "USD", billing_interval: "monthly" },
  { id: 2, plan_code: "professional", plan_name: "Professional", price_amount: "149", currency: "USD", billing_interval: "monthly" },
  { id: 3, plan_code: "business", plan_name: "Business", price_amount: "399", currency: "USD", billing_interval: "monthly" },
];

const base = (subscription, extra = {}) => ({
  account: { id: 1, status: "active" },
  subscription: {
    id: 10, status: "active", plan_code: "professional", plan_name: "Professional", currency: "USD",
    price_amount: "149", billing_interval: "monthly", is_complimentary: false, period_missing: false,
    current_period_start: "2026-12-01T00:00:00", current_period_end: "2027-01-01T00:00:00", ...subscription,
  },
  invoices: [], payments: [], quotes: [], ...extra,
});

const renderPage = async (payload) => {
  platformSelfServiceApi.getZoikoSubscription.mockResolvedValue(payload);
  platformSelfServiceApi.getWorkspaceUsage.mockResolvedValue({ counters: [] });
  platformSelfServiceApi.getPlanLimits.mockResolvedValue({ entitlements: [] });
  platformSelfServiceApi.getAvailablePlans.mockResolvedValue({ plans: PLANS });
  render(<MemoryRouter><WorkspaceZoikoSubscriptionPage /></MemoryRouter>);
  await screen.findByText("Current Period Start");
};

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("Zoiko Subscription page", () => {
  it("shows the period dates, the first invoice's total and balance, and the payment's date", async () => {
    await renderPage(base({}, {
      invoices: [{ id: 1, invoice_number: "PINV-1", status: "paid", currency: "USD", total_amount: "149.00",
                   balance_due: "0.00", issue_date: "2026-12-01", public_token: "t1" }],
      payments: [{ id: 1, payment_number: "PPAY-1", status: "cleared", amount: "149.00", currency: "USD",
                   payment_method: "card", created_at: "2026-12-02T10:00:00" }],
    }));
    expect(screen.getByText("Current Period End").parentElement).toHaveTextContent(/2027|Jan/);
    expect(screen.queryByText(/billing dates have not been set up/i)).toBeNull();
    const invoices = screen.getByText("Invoices from Zoiko").closest("div.bg-white");
    expect(within(invoices).getByText("Total")).toBeInTheDocument();
    expect(within(invoices).getAllByText("$149.00").length).toBeGreaterThanOrEqual(1);  // total shown even when paid
    expect(within(invoices).getByText("$0.00")).toBeInTheDocument();                       // balance due
    const payments = screen.getByText("Payments to Zoiko").closest("div.bg-white");
    expect(within(payments).getByText("Date")).toBeInTheDocument();
    expect(within(payments).getByText("PPAY-1")).toBeInTheDocument();
  });

  it("explains an active subscription whose billing dates were never set", async () => {
    await renderPage(base({ current_period_start: null, current_period_end: null, period_missing: true }));
    expect(screen.getByText(/billing dates have not been set up/i)).toBeInTheDocument();
  });

  it("labels a complimentary subscription instead of implying an unpaid one", async () => {
    await renderPage(base({ is_complimentary: true }));
    expect(screen.getByText(/Complimentary — Zoiko does not invoice this subscription/i)).toBeInTheDocument();
    expect(screen.queryByText(/billing dates have not been set up/i)).toBeNull();
  });

  it("offers self-serve Upgrade and no longer tells the org to contact a representative to change plan", async () => {
    await renderPage(base({}));
    await waitFor(() => expect(screen.getAllByText(/Upgrade/i).length).toBeGreaterThan(0));
    expect(screen.queryByText(/To move to a different plan, contact your Zoiko representative/i)).toBeNull();
    expect(screen.getByText(/Prices are shown in USD\./)).toBeInTheDocument();
  });
});
