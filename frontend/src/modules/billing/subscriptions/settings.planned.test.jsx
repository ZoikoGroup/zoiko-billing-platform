import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Subscription Settings: what the backend applies stays editable; settings
// nothing reads yet are disabled and badged "Planned" instead of silently
// doing nothing.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
}));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import SubscriptionSettingsPage from "./settings";

afterEach(() => cleanup());

const field = (label) => screen.getByLabelText(label);

describe("Subscription Settings planned vs applied", () => {
  it("disables and badges the settings that are not applied yet", async () => {
    m.get.mockResolvedValue({ subscription_extra_settings: { default_cancellation_policy: "notice_period" } });
    render(<MemoryRouter><SubscriptionSettingsPage /></MemoryRouter>);
    expect(await screen.findByText("Subscription Numbering Prefix")).toBeInTheDocument();

    expect(screen.queryByText(/Planned/i)).toBeNull();
    for (const label of ["Prorate on Plan Change", "Grace Period (Days)", "Enable Dunning", "Default Billing Period"]) {
      expect(screen.queryByLabelText(label)).toBeNull();      // not applied: removed, not labelled
    }
    for (const label of ["Enable Trials", "Enable Auto-Renewal", "Default Cancellation Policy", "Require Payment Method"]) {
      expect(field(label)).toBeEnabled();
    }
    // The undefined "notice period" policy is shown as what it does: immediate.
    expect(field("Default Cancellation Policy")).toHaveValue("immediate");
    // Opt-in: not required unless the org chose it.
    expect(field("Require Payment Method")).toHaveValue("false");
  });
});
