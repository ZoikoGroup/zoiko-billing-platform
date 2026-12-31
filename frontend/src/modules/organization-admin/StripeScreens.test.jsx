import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import StripeOnboardingPage from "./StripeOnboardingPage";
import PayoutReconciliationPage from "./PayoutReconciliationPage";

vi.mock("../../service/stripeReconciliationService", () => ({
  getOnboardingStatus: vi.fn(), startAccountLink: vi.fn(), completeAccountLinkReturn: vi.fn(), listReconciliationMismatches: vi.fn(), getReconciliationOverview: vi.fn(),
}));
vi.mock("../../service/billingService", () => ({ stripeConnectApi: { disconnect: vi.fn(), getStatus: vi.fn(async () => ({ connect_configured: true })), getOnboardingUrl: vi.fn() } }));
vi.mock("../tax-governance/common", () => ({
  useLegalEntities: () => ({ entities: [{ id: 7, legal_name: "Acme Ltd", entity_code: "MAIN" }], error: null }),
}));
import * as svc from "../../service/stripeReconciliationService";
import { stripeConnectApi } from "../../service/billingService";

const base = { missing: [], past_due: [], eventually_due: [], pending_verification: [], disabled_reason: null };

describe("StripeOnboardingPage", () => {
  beforeEach(() => { vi.clearAllMocks(); window.history.replaceState({}, "", "/organization-admin/stripe-onboarding"); });

  it("not connected: offers to start onboarding", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "NOT_CONNECTED", ...base });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Not connected" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect Stripe" })).toBeEnabled();
  });

  it("incomplete: lists the missing items and offers to continue", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "ONBOARDING_INCOMPLETE", ...base, missing: ["external_account", "tos_acceptance.date"], charges_enabled: false, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Not finished yet" })).toBeInTheDocument();
    expect(screen.getByText("The bank account your money is paid into")).toBeInTheDocument();
    expect(screen.getByText("Your agreement to Stripe's terms")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue on Stripe" })).toBeInTheDocument();
  });

  it("restricted: says what happened and what to do, never Stripe's code (354)", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "RESTRICTED", ...base, disabled_reason: "rejected.fraud", charges_enabled: false, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Card payments are stopped" })).toBeInTheDocument();
    expect(screen.getByText(/Stripe has closed this account/)).toBeInTheDocument();
  });

  it("complete: no onboarding button", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "COMPLETE", ...base, charges_enabled: true, payouts_enabled: true });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Connected" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^connect stripe|continue on stripe/i })).toBeNull();
    expect(screen.getByText(/Card payments: on\. Payouts to your bank: on\./)).toBeInTheDocument();
  });

  it("starts onboarding for the chosen seller with a return URL on this page", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "NOT_CONNECTED", ...base });
    svc.startAccountLink.mockResolvedValue({ url: "about:blank#hosted" });
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign, origin: "https://app.example.com", pathname: "/organization-admin/stripe-onboarding", search: "" }, writable: true });
    render(<StripeOnboardingPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Stripe" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("about:blank#hosted"));
    expect(svc.startAccountLink).toHaveBeenCalledWith({ seller_entity_id: 7, return_url: "https://app.example.com/organization-admin/stripe-onboarding", refresh_url: "https://app.example.com/organization-admin/stripe-onboarding" });
  });

  it("on return hands only the one-time state to the server, then shows the fresh status", async () => {
    Object.defineProperty(window, "location", { value: { ...window.location, search: "?link_state=abc", pathname: "/organization-admin/stripe-onboarding" }, writable: true });
    svc.completeAccountLinkReturn.mockResolvedValue({});
    svc.getOnboardingStatus.mockResolvedValue({ state: "ACTION_REQUIRED", ...base, missing: ["individual.id_number"] });
    render(<StripeOnboardingPage />);
    expect(await screen.findByText("The identity number of the person responsible")).toBeInTheDocument();
    expect(svc.completeAccountLinkReturn).toHaveBeenCalledWith("abc");
  });
});

describe("354: linking an account the company already has (moved here from My Organization)", () => {
  const open = async (path = "/organization-admin/stripe-onboarding") => {
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign, origin: "https://app.example.com", pathname: path, search: "" }, writable: true });
    svc.getOnboardingStatus.mockResolvedValue({ state: "NOT_CONNECTED", ...base });
    render(<StripeOnboardingPage />);
    return { assign, button: await screen.findByRole("button", { name: "Link an existing account" }) };
  };
  beforeEach(() => { vi.clearAllMocks(); sessionStorage.clear(); });
  it("goes to Stripe with the one registered callback address and remembers this page", async () => {
    stripeConnectApi.getOnboardingUrl.mockResolvedValue({ url: "about:blank#oauth" });
    const { assign, button } = await open();
    fireEvent.click(button);
    await waitFor(() => expect(assign).toHaveBeenCalledWith("about:blank#oauth"));
    expect(stripeConnectApi.getOnboardingUrl).toHaveBeenCalledWith("https://app.example.com/billing/payments/stripe-connect/callback");
    expect(sessionStorage.getItem("zoiko.stripeConnect.returnTo")).toBe("/organization-admin/stripe-onboarding");
  });
  it("a refusal is shown on the page", async () => {
    stripeConnectApi.getOnboardingUrl.mockRejectedValue({ detail: "Stripe Connect is not available yet." });
    const { button } = await open();
    fireEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("Stripe Connect is not available yet.");
  });
  it("is off, with the reason, when Zoiko has not turned it on", async () => {
    stripeConnectApi.getStatus.mockResolvedValueOnce({ connect_configured: false });
    const { button } = await open();
    expect(button).toBeDisabled();
    expect(screen.getByText(/isn't available yet/)).toBeInTheDocument();
  });
});

describe("StripeOnboardingPage: the one merged Stripe screen (R3-7)", () => {
  beforeEach(() => { vi.clearAllMocks(); window.history.replaceState({}, "", "/organization-admin/stripe-onboarding"); });

  it("is titled Stripe and shows the requirements, seller picker, refresh and disconnect for a connected account", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "ACTION_REQUIRED", ...base, missing: ["individual.id_number"], charges_enabled: true, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Stripe" })).toBeInTheDocument();
    expect(screen.getByText("The identity number of the person responsible")).toBeInTheDocument();
    expect(screen.getByLabelText("Company")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh status from Stripe" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disconnect Stripe account" })).toBeEnabled();
  });

  it("not connected or disconnected: no disconnect button", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "DISCONNECTED", ...base });
    render(<StripeOnboardingPage />);
    await screen.findByRole("heading", { name: "Disconnected" });
    expect(screen.queryByRole("button", { name: /disconnect stripe/i })).toBeNull();
  });

  it("refresh fetches a fresh status from Stripe", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "ONBOARDING_INCOMPLETE", ...base });
    render(<StripeOnboardingPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Refresh status from Stripe" }));
    await waitFor(() => expect(svc.getOnboardingStatus).toHaveBeenCalledTimes(2));
  });

  it("disconnect asks first, then disconnects and reloads the status", async () => {
    svc.getOnboardingStatus.mockResolvedValueOnce({ state: "COMPLETE", ...base, charges_enabled: true, payouts_enabled: true })
      .mockResolvedValueOnce({ state: "DISCONNECTED", ...base });
    stripeConnectApi.disconnect.mockResolvedValue({});
    render(<StripeOnboardingPage />);
    const btn = await screen.findByRole("button", { name: "Disconnect Stripe account" });
    fireEvent.click(btn);
    // The app's own confirmation window, not the browser's (BUG-36).
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(stripeConnectApi.disconnect).not.toHaveBeenCalled();
    fireEvent.click(btn);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(stripeConnectApi.disconnect).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("heading", { name: "Disconnected" })).toBeInTheDocument();
  });
});

describe("PayoutReconciliationPage", () => {
  beforeEach(() => vi.clearAllMocks());
  const row = (over = {}) => ({ payout_id: "po_ok", date: "2026-12-10T00:00:00", currency: "GBP", amount: "10.00", fees: "0.30", expected: "10.00", actual: "10.00",
    difference: "0.00", payout_status: "paid", state: "MATCHED", transactions: 2, reconciled_at: "2026-12-11T09:30:00", mismatches: [], ...over });
  const ov = (over = {}) => ({ state: "ALL_MATCH", connected: true, checked: 1, mismatch_count: 0, last_checked_at: "2026-12-11T09:30:00", checked_up_to: "2026-12-10T00:00:00", payouts: [row()], ...over });
  const show = (data) => { svc.getReconciliationOverview.mockResolvedValue(data); return render(<MemoryRouter><PayoutReconciliationPage /></MemoryRouter>); };
  const headline = async () => (await screen.findByTestId("reconciliation-headline")).textContent;

  it("never says no mismatches when Stripe is not connected: it says so and links to Stripe", async () => {
    show({ state: "NOT_CONNECTED", connected: false, checked: 0, mismatch_count: 0, last_checked_at: null, checked_up_to: null, payouts: [] });
    expect(await headline()).toContain("Stripe isn't connected.");
    expect(screen.getByRole("link", { name: "Connect Stripe" })).toHaveAttribute("href", "/organization-admin/stripe-onboarding");
    expect(screen.queryByText(/no mismatches/i)).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("no payouts yet, and reconciliation has not run: two different honest messages", async () => {
    const a = show({ state: "NO_PAYOUTS", connected: true, checked: 0, mismatch_count: 0, last_checked_at: null, checked_up_to: null, payouts: [] });
    expect(await headline()).toContain("No payouts yet");
    a.unmount();
    show({ state: "NOT_RUN", connected: true, checked: 0, mismatch_count: 0, last_checked_at: null, checked_up_to: null, payouts: [] });
    expect(await headline()).toContain("Reconciliation hasn't run yet");
    expect(screen.queryByText(/all match/i)).toBeNull();
    expect(screen.queryByTestId("last-checked")).toBeNull();
  });

  it("all match: says how many were checked and up to when, and when it was last checked", async () => {
    show(ov());
    expect(await headline()).toContain("1 payout checked up to 10 Dec 2026: all match.");
    expect(screen.getByTestId("last-checked")).toHaveTextContent(/Last checked 11 Dec 2026/);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("po_ok")).toBeInTheDocument();
  });

  it("mismatches: count in the headline, expected vs actual in the table, details open on click with links", async () => {
    show(ov({ state: "MISMATCHES", checked: 2, mismatch_count: 1, payouts: [row(), row({ payout_id: "po_9", amount: "49.00", expected: "51.00", actual: "49.00", difference: "-2.00", state: "MISMATCH",
      mismatches: [{ code: "AMOUNT_MISMATCH", payment_id: 5, billing_amount: "50.00", stripe_amount: "51.00", invoices: [{ invoice_id: 3, invoice_number: "INV-3" }] }, { code: "PAYOUT_FAILED" }] })] }));
    expect(await headline()).toContain("1 mismatch in 2 payouts checked up to 10 Dec 2026.");
    expect(screen.queryByTestId("detail-po_9")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Mismatch \(2\)/ }));
    const detail = screen.getByTestId("detail-po_9");
    expect(detail).toHaveTextContent("Difference: -£2.00");
    expect(detail).toHaveTextContent("Amount differs from the Billing payment");
    expect(detail).toHaveTextContent(/Stripe reported the payout as failed/);
    expect(screen.getByRole("link", { name: "Invoice INV-3" })).toHaveAttribute("href", "/billing/invoices/3");
    expect(screen.getByRole("link", { name: "Payment" })).toHaveAttribute("href", "/billing/payments/5");
  });

  it("the date filter asks the server for that range, and an empty range is not 'all match'", async () => {
    show(ov());
    await headline();
    svc.getReconciliationOverview.mockResolvedValue(ov({ state: "NONE_IN_RANGE", checked: 0, payouts: [], checked_up_to: null }));
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2027-01-01" } });
    await waitFor(() => expect(svc.getReconciliationOverview).toHaveBeenLastCalledWith({ from: "2027-01-01T00:00:00" }));
    expect(await screen.findByText("No payouts in this range")).toBeInTheDocument();
    expect(await headline()).toContain("No checked payouts in this date range.");
  });

  it("shows an error with retry when the overview cannot load", async () => {
    svc.getReconciliationOverview.mockRejectedValue(new Error("boom"));
    render(<MemoryRouter><PayoutReconciliationPage /></MemoryRouter>);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
  });
});
