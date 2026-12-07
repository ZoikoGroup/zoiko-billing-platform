import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const m = vi.hoisted(() => ({ readiness: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  stripeConnectApi: { getPaymentReadiness: (...a) => m.readiness(...a) },
}));

import OnlinePaymentBanner from "./OnlinePaymentBanner";

const renderBanner = () => render(<MemoryRouter><OnlinePaymentBanner /></MemoryRouter>);

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe("OnlinePaymentBanner", () => {
  it("offers Resume onboarding when Stripe onboarding is incomplete", async () => {
    m.readiness.mockResolvedValue({ available: false, reason: "onboarding_incomplete" });
    renderBanner();
    expect(await screen.findByText(/onboarding isn't finished/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /resume stripe onboarding/i })).toHaveAttribute("href", "/organization-admin/stripe-onboarding");
  });

  it("links to Stripe Connect setup when no account is connected", async () => {
    m.readiness.mockResolvedValue({ available: false, reason: "not_connected" });
    renderBanner();
    expect(await screen.findByRole("link", { name: /set up stripe connect/i })).toBeInTheDocument();
  });

  it("renders nothing when online payment is available", async () => {
    m.readiness.mockResolvedValue({ available: true, reason: null });
    const { container } = renderBanner();
    await Promise.resolve();
    await Promise.resolve();
    expect(container).toBeEmptyDOMElement();
  });
});
