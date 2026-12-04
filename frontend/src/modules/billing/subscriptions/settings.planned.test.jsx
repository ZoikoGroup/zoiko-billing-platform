import { describe, it, expect, vi, afterEach, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Subscription Settings: every field shown works. Proration, alignment and the default period are in the
// subscription settings blob. The grace period is the configuration's own column, edited under Billing
// settings -> Collections; this page now shows it read-only with a link (no second editor), so it is
// no longer an input here and is no longer sent on save.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
}));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import SubscriptionSettingsPage from "./settings";

beforeEach(() => { m.update.mockResolvedValue({}); });
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const field = (label) => screen.getByLabelText(label);

describe("Subscription Settings", () => {
  it("shows working settings with today's behaviour as the default", async () => {
    m.get.mockResolvedValue({ subscription_extra_settings: { default_cancellation_policy: "notice_period" } });
    render(<MemoryRouter><SubscriptionSettingsPage /></MemoryRouter>);
    expect(await screen.findByText("Subscription numbering")).toBeInTheDocument();

    expect(screen.queryByText(/Planned/i)).toBeNull();
    for (const label of ["Enable Dunning", "Subscription Logo URL"]) {
      expect(screen.queryByLabelText(label)).toBeNull();      // nothing reads them: not on the page
    }
    for (const label of ["Enable Trials", "Enable Auto-Renewal", "Default Cancellation Policy", "Require Payment Method",
      "Default billing period", "Prorate on plan change", "Prorate on cancel", "Billing cycle alignment"]) {
      expect(field(label)).toBeEnabled();
    }
    expect(field("Default Cancellation Policy")).toHaveValue("immediate");          // the undefined "notice period" = immediate
    expect(field("Require Payment Method")).toHaveValue("false");
    // Defaults equal what the server does for an org that never saved them.
    expect(field("Prorate on plan change")).toHaveValue("false");
    expect(field("Prorate on cancel")).toHaveValue("false");
    expect(screen.queryByLabelText("Grace period")).toBeNull();                  // read-only reference
    expect(screen.getByText("0 days")).toBeInTheDocument();
    expect(field("Billing cycle alignment")).toHaveValue("anniversary");
  });

  it("saves proration, alignment and period to the blob and leaves the grace period column alone", async () => {
    m.get.mockResolvedValue({ grace_period_days: 4, subscription_extra_settings: { prorate_on_cancel: true, billing_cycle_alignment: "calendar_month", default_billing_period: "annual" } });
    render(<MemoryRouter><SubscriptionSettingsPage /></MemoryRouter>);
    await screen.findByText("Subscription numbering");
    expect(screen.getByText("4 days")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /change in billing settings/i })).toHaveAttribute("href", "/billing/settings");
    expect(field("Prorate on cancel")).toHaveValue("true");
    expect(field("Billing cycle alignment")).toHaveValue("calendar_month");
    expect(field("Default billing period")).toHaveValue("annual");

    fireEvent.change(field("Prorate on plan change"), { target: { value: "true" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const sent = m.update.mock.calls[0][0];
    expect(sent).not.toHaveProperty("grace_period_days");
    expect(sent.subscription_extra_settings).toMatchObject({ prorate_on_change: true, prorate_on_cancel: true,
      billing_cycle_alignment: "calendar_month", default_billing_period: "annual" });
    expect(sent.subscription_extra_settings).not.toHaveProperty("grace_period_days");
    expect(sent.subscription_extra_settings).not.toHaveProperty("enable_dunning");
  });
});
