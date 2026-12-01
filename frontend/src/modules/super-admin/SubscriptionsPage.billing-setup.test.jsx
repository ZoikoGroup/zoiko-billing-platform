import { fireEvent, render, screen, waitFor, within, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Super Admin Subscriptions: an ACTIVE subscription with no billing dates is
// flagged and can be repaired ("Set up billing": invoice one period from now,
// or complimentary with a recorded reason); creating an Active subscription
// offers complimentary / manual instead of the first invoice.

const commercial = vi.hoisted(() => ({
  listCommercialSubscriptions: vi.fn(),
  createCommercialSubscription: vi.fn(),
  setCommercialSubscriptionStatus: vi.fn(),
  backfillCommercialSubscriptionBilling: vi.fn(),
  changeCommercialSubscriptionPlan: vi.fn(),
  listCommercialAccounts: vi.fn(),
  listCommercialPlans: vi.fn(),
  listOrganizations: vi.fn(),
}));
vi.mock("../../service/commercialService", () => commercial);

import SubscriptionsPage from "./SubscriptionsPage";

const sub = (o) => ({
  id: 7, commercial_account_id: 1, organization_id: 3, organization_code: "NA", organization_name: "NA Org",
  commercial_plan_id: 10, plan_code: "professional", plan_name: "Professional", status: "active",
  start_at: null, end_at: null, current_period_start: null, current_period_end: null,
  trial_ends_at: null, recovery_ends_at: null, created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z",
  is_complimentary: false, complimentary_reason: null, period_missing: false, ...o,
});

beforeEach(() => {
  vi.clearAllMocks();
  commercial.listCommercialPlans.mockResolvedValue({ plans: [{ id: 10, plan_code: "professional", plan_name: "Professional", status: "active" }], total: 1 });
  commercial.listCommercialAccounts.mockResolvedValue({ accounts: [], total: 0 });
  commercial.listOrganizations.mockResolvedValue({ organizations: [{ organization_id: 3, organization_code: "NA", organization_name: "NA Org" }], total: 1 });
});
afterEach(() => cleanup());

describe("Subscriptions: billing setup", () => {
  it("flags an active subscription with no billing dates and sets up billing for the current period", async () => {
    commercial.listCommercialSubscriptions.mockResolvedValue({ subscriptions: [sub({ period_missing: true })], total: 1 });
    commercial.backfillCommercialSubscriptionBilling.mockResolvedValue(sub({ organization_code: "NA" }));
    render(<SubscriptionsPage embedded />);
    const row = (await screen.findByText("NA Org")).closest("tr");
    expect(within(row).getByText("No billing dates")).toBeInTheDocument();

    fireEvent.click(within(row).getByRole("button", { name: /set up billing/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/Nothing is billed retroactively/i);
    fireEvent.click(within(dialog).getByRole("button", { name: /^set up billing$/i }));
    await waitFor(() => expect(commercial.backfillCommercialSubscriptionBilling).toHaveBeenCalledWith(7, { mode: "invoice" }));
  });

  it("complimentary needs a reason before it is sent", async () => {
    commercial.listCommercialSubscriptions.mockResolvedValue({ subscriptions: [sub({ period_missing: true })], total: 1 });
    commercial.backfillCommercialSubscriptionBilling.mockResolvedValue(sub({}));
    render(<SubscriptionsPage embedded />);
    const row = (await screen.findByText("NA Org")).closest("tr");
    fireEvent.click(within(row).getByRole("button", { name: /set up billing/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByLabelText(/complimentary \/ manual/i));
    fireEvent.click(within(dialog).getByRole("button", { name: /^set up billing$/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/reason/i);
    expect(commercial.backfillCommercialSubscriptionBilling).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "Design partner" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^set up billing$/i }));
    await waitFor(() => expect(commercial.backfillCommercialSubscriptionBilling)
      .toHaveBeenCalledWith(7, { mode: "complimentary", reason: "Design partner" }));
  });

  it("shows a Complimentary badge and no setup button for a complimentary subscription", async () => {
    commercial.listCommercialSubscriptions.mockResolvedValue({
      subscriptions: [sub({ is_complimentary: true, complimentary_reason: "Pilot", current_period_start: "2026-12-01T00:00:00Z", current_period_end: "2027-01-01T00:00:00Z" })],
      total: 1,
    });
    render(<SubscriptionsPage embedded />);
    const row = (await screen.findByText("NA Org")).closest("tr");
    expect(within(row).getByText("Complimentary")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /set up billing/i })).toBeNull();
    expect(within(row).queryByText("No billing dates")).toBeNull();
  });
});
