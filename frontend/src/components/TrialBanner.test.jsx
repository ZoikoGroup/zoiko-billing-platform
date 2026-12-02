import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { useAuth } = vi.hoisted(() => ({ useAuth: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth }));

const mockNavigate = vi.fn();
vi.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }));

const { platformSelfServiceApi } = vi.hoisted(() => ({
  platformSelfServiceApi: {
    getZoikoSubscription: vi.fn(),
    convertTrialToPaid: vi.fn(),
  },
}));
// Mocked as a passthrough (no real caching here) so each test's per-call
// mockResolvedValue/toHaveBeenCalledTimes assertions keep working exactly as
// before -- these tests exercise TrialBanner's contract with the service
// layer, not platformSelfServiceApi's own cache (an untested implementation
// detail, same convention as orgAdminService's analogous cache).
vi.mock("../service/platformSelfServiceApi", () => ({
  platformSelfServiceApi,
  getZoikoSubscriptionCached: (...args) => platformSelfServiceApi.getZoikoSubscription(...args),
  invalidateZoikoSubscriptionCache: vi.fn(),
}));

import TrialBanner from "./TrialBanner";

const inDays = (n) => new Date(Date.now() + n * 86400000).toISOString();

const TRIALING_SUB = { id: 7, status: "trialing", trial_ends_at: inDays(13) };
const RECOVERY_SUB = { id: 8, status: "trial_recovery", recovery_ends_at: inDays(4) };
const ACTIVE_SUB = { id: 9, status: "active", trial_ends_at: inDays(13) };

function setup({ role = "billing_admin", subscription = TRIALING_SUB } = {}) {
  useAuth.mockReturnValue({ role });
  platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({ subscription });
  return render(<TrialBanner />);
}

const fireConvert = () => fireEvent.click(screen.getByRole("button", { name: /paid plan|restore full access/i }));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  const realHref = window.location.href;
  Object.defineProperty(window, "location", {
    value: { href: realHref },
    writable: true,
    configurable: true,
  });
});

afterEach(() => {
  mockNavigate.mockReset();
});

describe("TrialBanner visibility", () => {
  it("renders while TRIALING with the remaining days badge", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("status", { name: /trial subscription banner/i })).toBeInTheDocument());
    expect(screen.getByText("13 days left")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /continue with paid plan/i })).toBeInTheDocument();
  });

  it("renders the recovery variant while TRIAL_RECOVERY", async () => {
    setup({ subscription: RECOVERY_SUB });
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    expect(screen.getByText(/recovery window/i)).toBeInTheDocument();
    expect(screen.getByText("Read / Export only")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /restore full access/i })).toBeInTheDocument();
  });

  it("never renders for a super_admin", async () => {
    setup({ role: "super_admin", subscription: TRIALING_SUB });
    await waitFor(() => expect(platformSelfServiceApi.getZoikoSubscription).not.toHaveBeenCalled());
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does not render for an active subscription", async () => {
    setup({ subscription: ACTIVE_SUB });
    await waitFor(() => expect(platformSelfServiceApi.getZoikoSubscription).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("stays hidden for this session once dismissed", async () => {
    const { unmount } = setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /dismiss trial banner/i }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    unmount();

    // A fresh mount in the same session honors the dismissal.
    vi.clearAllMocks();
    platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({ subscription: TRIALING_SUB });
    setup();
    await waitFor(() => expect(platformSelfServiceApi.getZoikoSubscription).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  });
});

describe("TrialBanner CTA", () => {
  it("redirects to Stripe Checkout on mode=checkout", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({
      mode: "checkout",
      checkout_url: "https://checkout.stripe.com/c/pay/cs_test_abc",
    });
    fireConvert();
    await waitFor(() => {
      expect(platformSelfServiceApi.convertTrialToPaid).toHaveBeenCalledWith({ payment_method: "card" });
      expect(window.location.href).toBe("https://checkout.stripe.com/c/pay/cs_test_abc");
    });
  });

  it("posts the convert endpoint and forwards to the assisted quote for no self-serve price", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({
      mode: "assisted_quote",
      quote_url: "https://app.example.com/platform-quote/TOKEN123",
    });
    fireConvert();
    await waitFor(() => expect(window.location.href).toBe("https://app.example.com/platform-quote/TOKEN123"));
  });

  it("navigates to the public invoice when platform Stripe is unavailable (invoice_due)", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({ mode: "invoice_due", public_token: "INVTOKEN9" });
    fireConvert();
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith("/platform-invoice/INVTOKEN9"));
  });

  it("surfaces a conversion failure without hiding the trial", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    platformSelfServiceApi.convertTrialToPaid.mockRejectedValue(new Error("Stripe is not configured"));
    fireConvert();
    await waitFor(() => expect(screen.getByText(/stripe is not configured/i)).toBeInTheDocument());
    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("cannot be dismissed on a dashboard route", async () => {
    Object.defineProperty(window, "location", {
      value: { href: "http://localhost/", pathname: "/organization-admin/dashboard" },
      writable: true,
      configurable: true,
    });
    setup();
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /dismiss trial banner/i })).not.toBeInTheDocument();
    expect(screen.getByText(/carry a .Free trial. banner/)).toBeInTheDocument();
  });
});

describe("TrialBanner after the trial", () => {
  const SUSPENDED_SUB = { id: 11, status: "suspended", trial_ends_at: inDays(-30), current_period_start: null };

  it("shows a non-dismissible suspension warning that converts to a paid plan", async () => {
    setup({ subscription: SUSPENDED_SUB });
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    expect(screen.getByText("Your account is suspended")).toBeInTheDocument();
    expect(screen.getByText(/free trial ended without payment/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /dismiss trial banner/i })).not.toBeInTheDocument();
    platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({ mode: "checkout", checkout_url: "https://checkout.stripe.com/c/pay/cs_x" });
    fireEvent.click(screen.getByRole("button", { name: /reactivate/i }));
    await waitFor(() => expect(window.location.href).toBe("https://checkout.stripe.com/c/pay/cs_x"));
  });

  it("pays an existing open invoice directly instead of creating a new one", async () => {
    useAuth.mockReturnValue({ role: "org_admin" });
    platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({
      subscription: { id: 12, status: "pending" },
      invoices: [{ id: 1, status: "issued", balance_due: "49.00", public_token: "TOK1" }],
    });
    render(<TrialBanner />);
    await waitFor(() => expect(screen.getByText(/waiting for its first payment/i)).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /complete payment|^pay$/i }));
    expect(mockNavigate).toHaveBeenCalledWith("/platform-invoice/TOK1/checkout");
    expect(platformSelfServiceApi.convertTrialToPaid).not.toHaveBeenCalled();
  });

  it("offers to start a trial when the organization has no subscription", async () => {
    platformSelfServiceApi.startTrial = vi.fn().mockResolvedValue({});
    useAuth.mockReturnValue({ role: "org_admin" });
    platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({ account: { id: 3 }, subscription: null });
    render(<TrialBanner />);
    await waitFor(() => expect(screen.getByText(/doesn't have a Zoiko plan yet/i)).toBeInTheDocument());
    platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({ account: { id: 3 }, subscription: TRIALING_SUB });
    fireEvent.click(screen.getByRole("button", { name: /start free trial|start trial/i }));
    await waitFor(() => expect(platformSelfServiceApi.startTrial).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByText("13 days left")).toBeInTheDocument());
  });
});

describe("TrialBanner when the trial was already used", () => {
  it("never offers a second trial; it blocks and points to the plans", async () => {
    useAuth.mockReturnValue({ role: "org_admin" });
    platformSelfServiceApi.getZoikoSubscription.mockResolvedValue({ account: { id: 3, trial_eligible: false }, subscription: null });
    render(<TrialBanner />);
    await waitFor(() => expect(screen.getByText(/free trial is over/i)).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /start free trial/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /dismiss trial banner/i })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /choose a plan|plans/i }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/workspace/zoiko-subscription");
  });
});
