import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import StripeOnboardingPage from "./StripeOnboardingPage";
import PayoutReconciliationPage from "./PayoutReconciliationPage";

vi.mock("../../service/stripeReconciliationService", () => ({
  getOnboardingStatus: vi.fn(), startAccountLink: vi.fn(), completeAccountLinkReturn: vi.fn(), listReconciliationMismatches: vi.fn(),
}));
vi.mock("../../service/billingService", () => ({ stripeConnectApi: { disconnect: vi.fn() } }));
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
    expect(screen.getByRole("button", { name: "Start onboarding" })).toBeEnabled();
  });

  it("incomplete: lists the missing items and offers to continue", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "ONBOARDING_INCOMPLETE", ...base, missing: ["external_account", "tos_acceptance.date"], charges_enabled: false, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Onboarding incomplete" })).toBeInTheDocument();
    expect(screen.getByText("external_account")).toBeInTheDocument();
    expect(screen.getByText("tos_acceptance.date")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue onboarding" })).toBeInTheDocument();
  });

  it("restricted: shows Stripe's reason", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "RESTRICTED", ...base, disabled_reason: "rejected.fraud", charges_enabled: false, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Restricted" })).toBeInTheDocument();
    expect(screen.getByText(/rejected\.fraud/)).toBeInTheDocument();
  });

  it("complete: no onboarding button", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "COMPLETE", ...base, charges_enabled: true, payouts_enabled: true });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Complete" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /onboarding/i })).toBeNull();
    expect(screen.getByText(/Charges: enabled\. Payouts: enabled\./)).toBeInTheDocument();
  });

  it("starts onboarding for the chosen seller with a return URL on this page", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "NOT_CONNECTED", ...base });
    svc.startAccountLink.mockResolvedValue({ url: "about:blank#hosted" });
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign, origin: "https://app.example.com", pathname: "/organization-admin/stripe-onboarding", search: "" }, writable: true });
    render(<StripeOnboardingPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Start onboarding" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("about:blank#hosted"));
    expect(svc.startAccountLink).toHaveBeenCalledWith({ seller_entity_id: 7, return_url: "https://app.example.com/organization-admin/stripe-onboarding", refresh_url: "https://app.example.com/organization-admin/stripe-onboarding" });
  });

  it("on return hands only the one-time state to the server, then shows the fresh status", async () => {
    Object.defineProperty(window, "location", { value: { ...window.location, search: "?link_state=abc", pathname: "/organization-admin/stripe-onboarding" }, writable: true });
    svc.completeAccountLinkReturn.mockResolvedValue({});
    svc.getOnboardingStatus.mockResolvedValue({ state: "ACTION_REQUIRED", ...base, missing: ["individual.id_number"] });
    render(<StripeOnboardingPage />);
    expect(await screen.findByText("individual.id_number")).toBeInTheDocument();
    expect(svc.completeAccountLinkReturn).toHaveBeenCalledWith("abc");
  });
});

describe("StripeOnboardingPage: the one merged Stripe screen (R3-7)", () => {
  beforeEach(() => { vi.clearAllMocks(); window.history.replaceState({}, "", "/organization-admin/stripe-onboarding"); });

  it("is titled Stripe and shows the requirements, seller picker, refresh and disconnect for a connected account", async () => {
    svc.getOnboardingStatus.mockResolvedValue({ state: "ACTION_REQUIRED", ...base, missing: ["individual.id_number"], charges_enabled: true, payouts_enabled: false });
    render(<StripeOnboardingPage />);
    expect(await screen.findByRole("heading", { name: "Stripe" })).toBeInTheDocument();
    expect(screen.getByText("individual.id_number")).toBeInTheDocument();
    expect(screen.getByLabelText("Seller legal entity")).toBeInTheDocument();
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

  it("empty state", async () => {
    svc.listReconciliationMismatches.mockResolvedValue({ count: 0, items: [] });
    render(<MemoryRouter><PayoutReconciliationPage /></MemoryRouter>);
    expect(await screen.findByText("No mismatches")).toBeInTheDocument();
  });

  it("lists mismatches with links to the invoice and payment", async () => {
    svc.listReconciliationMismatches.mockResolvedValue({
      count: 1,
      items: [{ payout_id: "po_9", currency: "GBP", payout_amount: "49.00", status: "paid", net: "51.00", fees: "0.00",
        mismatches: [{ code: "AMOUNT_MISMATCH", payment_id: 5, billing_amount: "50.00", stripe_amount: "51.00", invoices: [{ invoice_id: 3, invoice_number: "INV-3" }] },
                     { code: "PAYOUT_FAILED" }] }],
    });
    render(<MemoryRouter><PayoutReconciliationPage /></MemoryRouter>);
    expect(await screen.findByText("po_9")).toBeInTheDocument();
    expect(screen.getByText("Amount differs from the Billing payment")).toBeInTheDocument();
    expect(screen.getByText(/Stripe reported the payout as failed/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Invoice INV-3" })).toHaveAttribute("href", "/billing/invoices/3");
    expect(screen.getByRole("link", { name: "Payment" })).toHaveAttribute("href", "/billing/payments/5");
  });

  it("shows an error with retry when the list cannot load", async () => {
    svc.listReconciliationMismatches.mockRejectedValue(new Error("boom"));
    render(<MemoryRouter><PayoutReconciliationPage /></MemoryRouter>);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
  });
});
