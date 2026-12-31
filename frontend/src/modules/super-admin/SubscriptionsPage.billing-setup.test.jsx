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
  getFirstPlatformInvoice: vi.fn(),
  listCommercialAccounts: vi.fn(),
  listCommercialPlans: vi.fn(),
  listOrganizations: vi.fn(),
}));
vi.mock("../../service/commercialService", () => commercial);
const help = vi.hoisted(() => vi.fn());
vi.mock("../../service/reasonHelpService", () => ({ getReasonHelp: help }));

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
  help.mockResolvedValue({});
  commercial.getFirstPlatformInvoice.mockResolvedValue({ allowed: true, message: null, amount: "149.00", currency: "USD", interval: "monthly" });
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
    await within(dialog).findByText(/First invoice: \$149\.00/);
    expect(within(dialog).getAllByRole("radio").some((r) => r.checked)).toBe(false);          // item 378: nothing is chosen beforehand
    fireEvent.click(within(dialog).getByRole("button", { name: /^set up billing$/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/choose how it is billed/i);
    fireEvent.click(within(dialog).getByLabelText(/raise the first platform invoice/i));
    fireEvent.click(within(dialog).getByRole("button", { name: /^set up billing$/i }));
    await screen.findByText(/first platform invoice of \$149\.00/i);
    expect(commercial.backfillCommercialSubscriptionBilling).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Raise the invoice" }));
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

    fireEvent.change(within(dialog).getByRole("textbox", { name: /reason/i }), { target: { value: "Design partner" } });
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

describe("Subscriptions: create (item 378)", () => {
  const open = async (org = {}) => {
    commercial.listCommercialSubscriptions.mockResolvedValue({ subscriptions: [], total: 0 });
    commercial.listCommercialAccounts.mockResolvedValue({ accounts: [{ organization_id: 3, organization_code: "ZO3", organization_name: "Demo Mobile", billing_classification: "commercial_standalone", ...org }], total: 1 });
    commercial.createCommercialSubscription.mockResolvedValue(sub({ organization_code: "ZO3" }));
    render(<SubscriptionsPage embedded />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Create subscription" }))[0]);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: /Demo Mobile/ });
    fireEvent.change(within(dialog).getByLabelText(/^Organization/), { target: { value: "3" } });
    fireEvent.change(within(dialog).getByLabelText(/^Plan/), { target: { value: "10" } });
    fireEvent.change(within(dialog).getByLabelText(/Initial status/), { target: { value: "active" } });
    return dialog;
  };
  const send = (dialog) => fireEvent.click(within(dialog).getByRole("button", { name: "Create subscription" }));

  it("chooses nothing itself, and asks with the amount before the first invoice is raised", async () => {
    const dialog = await open();
    await within(dialog).findByText(/First invoice: \$149\.00/);
    expect(within(dialog).getAllByRole("radio").some((r) => r.checked)).toBe(false);
    send(dialog);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/choose how it is billed/i);
    fireEvent.click(within(dialog).getByLabelText(/raise the first platform invoice/i));
    send(dialog);
    await screen.findByText("Invoice Demo Mobile $149.00?");
    expect(commercial.createCommercialSubscription).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Raise the invoice" }));
    await waitFor(() => expect(commercial.createCommercialSubscription).toHaveBeenCalledWith({ organization_id: 3, plan_id: 10, status: "active" }));
  });

  it("allows only complimentary for a test organization, with a reason suggested from its facts", async () => {
    commercial.getFirstPlatformInvoice.mockResolvedValue({ allowed: false, message: "This organization is classified as Sandbox, not Commercial Standalone.", amount: "149.00", currency: "USD", interval: "monthly" });
    help.mockResolvedValue({ token: "t", suggestion: "ZO3 gets Professional without a platform invoice: test organisation, no platform charge." });
    const dialog = await open({ billing_classification: "sandbox" });
    await within(dialog).findByText(/classified as Sandbox/);
    expect(within(dialog).getByLabelText(/raise the first platform invoice/i)).toBeDisabled();
    fireEvent.click(within(dialog).getByLabelText(/complimentary \/ manual/i));
    fireEvent.click(await within(dialog).findByRole("button", { name: "Use this reason" }));
    expect(help).toHaveBeenCalledWith({ staff: true, action: "request", type: "complimentary", ids: [3, 10] });
    expect(commercial.createCommercialSubscription).not.toHaveBeenCalled();
    send(dialog);
    await waitFor(() => expect(commercial.createCommercialSubscription).toHaveBeenCalledWith({ organization_id: 3, plan_id: 10, status: "active", complimentary: true,
      complimentary_reason: "ZO3 gets Professional without a platform invoice: test organisation, no platform charge." }));
  });

  it("asks the same before a pending subscription is activated", async () => {
    commercial.listCommercialSubscriptions.mockResolvedValue({ subscriptions: [sub({ status: "pending" })], total: 1 });
    commercial.setCommercialSubscriptionStatus.mockResolvedValue(sub({}));
    render(<SubscriptionsPage embedded />);
    const row = (await screen.findByText("NA Org")).closest("tr");
    fireEvent.change(within(row).getByLabelText(/Status change/), { target: { value: "active" } });
    fireEvent.click(within(row).getByRole("button", { name: "Apply" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText(/First invoice: \$149\.00/);
    fireEvent.click(within(dialog).getByLabelText(/raise the first platform invoice/i));
    fireEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
    fireEvent.click(await screen.findByRole("button", { name: "Raise the invoice" }));
    await waitFor(() => expect(commercial.setCommercialSubscriptionStatus).toHaveBeenCalledWith(7, "active", {}));
  });
});
