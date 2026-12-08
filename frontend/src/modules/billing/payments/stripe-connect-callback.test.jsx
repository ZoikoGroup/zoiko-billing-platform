import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

const m = vi.hoisted(() => ({ complete: vi.fn() }));

vi.mock("../../../service/billingService", () => ({
  stripeConnectApi: { completeOAuth: (...a) => m.complete(...a) },
}));
vi.mock("../../../components/HRPage", () => ({
  default: ({ children }) => <div>{children}</div>,
}));

import StripeConnectCallbackPage from "./stripe-connect-callback";
import {
  rememberStripeConnectReturnPath,
  takeStripeConnectReturnPath,
  STRIPE_CONNECT_DEFAULT_RETURN_PATH,
} from "./stripeConnectReturn";

function renderAt(url) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/billing/payments/stripe-connect/callback" element={<StripeConnectCallbackPage />} />
        <Route path="/organization-admin/organization" element={<p>ORG PAGE</p>} />
        <Route path="/organization-admin/stripe-onboarding" element={<p>ONBOARDING PAGE</p>} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("Stripe Connect callback page", () => {
  it("completes the OAuth exchange and returns to the page that started it", async () => {
    m.complete.mockResolvedValue({ connected: true });
    rememberStripeConnectReturnPath("/organization-admin/organization");

    renderAt("/billing/payments/stripe-connect/callback?code=ac_123&state=st_456");

    expect(await screen.findByText("Stripe account connected")).toBeInTheDocument();
    expect(m.complete).toHaveBeenCalledWith("ac_123", "st_456");
    expect(await screen.findByText("ORG PAGE", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(sessionStorage.getItem("zoiko.stripeConnect.returnTo")).toBeNull();
  });

  it("shows Stripe's error and offers a way back without exchanging a code", async () => {
    rememberStripeConnectReturnPath("/organization-admin/organization");

    renderAt("/billing/payments/stripe-connect/callback?error=access_denied&error_description=The+user+denied+your+request");

    expect(await screen.findByText("Stripe connection was cancelled. No account was connected.")).toBeInTheDocument();
    expect(m.complete).not.toHaveBeenCalled();
    screen.getByRole("button", { name: /back/i }).click();
    await waitFor(() => expect(screen.getByText("ORG PAGE")).toBeInTheDocument());
  });

  it("falls back to the Stripe onboarding page when no start page was remembered", async () => {
    m.complete.mockResolvedValue({ connected: true });
    renderAt("/billing/payments/stripe-connect/callback?code=ac_1&state=st_1");
    expect(await screen.findByText("ONBOARDING PAGE", {}, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("stripeConnectReturn", () => {
  it("rejects anything that is not a same-origin app path", () => {
    for (const bad of ["//evil.example.com", "/\\evil.example.com", "https://evil.example.com", "", null]) {
      sessionStorage.clear();
      rememberStripeConnectReturnPath(bad);
      expect(takeStripeConnectReturnPath()).toBe(STRIPE_CONNECT_DEFAULT_RETURN_PATH);
    }
  });
});
