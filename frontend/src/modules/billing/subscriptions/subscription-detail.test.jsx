import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, act, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// This suite focuses on the plan-change action of the subscription detail
// page: a real, money-affecting write path. It proves the actual
// subscriptionApi.changePlan(id, newPlanId) call only fires when the user
// has (a) opened the "Change Plan" panel, (b) selected a different plan, and
// (c) pressed the panel's own "Confirm Change" button -- never earlier.

const SUB_ID = "42";

const mockSubGet = vi.fn();
const mockSubListEvents = vi.fn();
const mockSubListPlans = vi.fn();
const mockSubChangePlan = vi.fn();
const mockSubPause = vi.fn();
const mockSubResume = vi.fn();
const mockSubCancel = vi.fn();
const mockSubActivate = vi.fn();
const mockSubRenew = vi.fn();
const mockSubGenerateInvoice = vi.fn();
const mockSubInvoicePreview = vi.fn();

const mockCustomerGet = vi.fn();
const mockContractGet = vi.fn();
const mockInvoiceList = vi.fn();
const mockPaymentList = vi.fn();
const mockAuditList = vi.fn();
const mockSettingsGetConfig = vi.fn();
const mockNavigate = vi.fn();

vi.mock("../../../service/billingService", () => ({
  subscriptionApi: {
    get: (...args) => mockSubGet(...args),
    listEvents: (...args) => mockSubListEvents(...args),
    listPlans: (...args) => mockSubListPlans(...args),
    changePlan: (...args) => mockSubChangePlan(...args),
    pause: (...args) => mockSubPause(...args),
    resume: (...args) => mockSubResume(...args),
    cancel: (...args) => mockSubCancel(...args),
    activate: (...args) => mockSubActivate(...args),
    renew: (...args) => mockSubRenew(...args),
    invoicePreview: (...args) => mockSubInvoicePreview(...args),
    generateInvoice: (...args) => mockSubGenerateInvoice(...args),
  },
  contractApi: { get: (...args) => mockContractGet(...args) },
  customerApi: { get: (...args) => mockCustomerGet(...args) },
  invoiceApi: { list: (...args) => mockInvoiceList(...args) },
  paymentApi: { list: (...args) => mockPaymentList(...args) },
  auditApi: { list: (...args) => mockAuditList(...args) },
  settingsApi: { getConfig: (...args) => mockSettingsGetConfig(...args) },
}));

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useParams: () => ({ id: SUB_ID }),
    useNavigate: () => mockNavigate,
  };
});

import SubscriptionDetailPage from "./subscription-detail";

const CURRENT_PLAN = { id: 1, plan_name: "Basic Plan", is_active: true, billing_period: "monthly", pricing_model: "flat", unit_price: 100 };
const NEW_PLAN = { id: 2, plan_name: "Pro Plan", is_active: true, billing_period: "monthly", pricing_model: "flat", unit_price: 200 };

function makeSubscription(overrides = {}) {
  return {
    id: 42,
    subscription_number: "SUB-0042",
    status: "active",
    plan_id: CURRENT_PLAN.id,
    plan_name: CURRENT_PLAN.plan_name,
    customer_id: null,
    contract_id: null,
    amount: 100,
    unit_price: 100,
    quantity: 1,
    currency: "USD",
    ...overrides,
  };
}

function renderDetailPage(subscriptionOverrides = {}) {
  mockSubGet.mockResolvedValue(makeSubscription(subscriptionOverrides));
  mockSubListEvents.mockResolvedValue([]);
  mockSubInvoicePreview.mockResolvedValue({ can_generate: true, period_start: "2026-12-10", period_end: "2027-01-10", billing_date: "2026-12-10", total: "100.00" });
  mockSubListPlans.mockResolvedValue([CURRENT_PLAN, NEW_PLAN]);
  mockInvoiceList.mockResolvedValue([]);
  mockPaymentList.mockResolvedValue([]);
  mockAuditList.mockResolvedValue([]);
  mockSettingsGetConfig.mockResolvedValue({});

  return render(
    <MemoryRouter>
      <SubscriptionDetailPage />
    </MemoryRouter>
  );
}

async function loadDetailPage(subscriptionOverrides = {}) {
  renderDetailPage(subscriptionOverrides);
  const trigger = await screen.findByRole("button", { name: /change plan/i });
  // Let the fire-and-forget invoice/payment/audit fetches settle so later
  // assertions aren't racing stray state updates.
  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
  return trigger;
}

async function openChangePlanModal() {
  const trigger = await loadDetailPage();
  fireEvent.click(trigger);
  const planButton = await screen.findByRole("button", { name: /pro plan/i });
  return planButton;
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("SubscriptionDetailPage — mount", () => {
  it("fetches the subscription and its events by id on mount", async () => {
    await loadDetailPage();

    expect(mockSubGet).toHaveBeenCalledTimes(1);
    expect(mockSubGet).toHaveBeenCalledWith(SUB_ID);
    expect(mockSubListEvents).toHaveBeenCalledTimes(1);
    expect(mockSubListEvents.mock.calls[0][0]).toBe(SUB_ID);
  });
});

it("BUG-56: long values are right-aligned with a gap from the label, and amounts carry the currency", async () => {
  await loadDetailPage({ customer_name: "Apex Technologies Pvt Ltd", currency: "INR" });
  const value = screen.getByText("Apex Technologies Pvt Ltd");
  expect(value).toHaveClass("text-right");
  expect(value.parentElement).toHaveClass("gap-4", "items-start");
  expect(screen.getByText("Monthly Amount").parentElement).toHaveTextContent("₹100.00");
  expect(screen.queryByText("*")).toBeNull();
});

it.each([["paused", "Paused by Customer"], ["past_due", "Past due - action required"]])("BUG-57: no stray asterisk when %s", async (status, text) => {
  renderDetailPage({ status });
  const label = await screen.findByText(text);
  expect(label.parentElement.textContent).toBe(text);
  expect(document.body.textContent).not.toContain("*");
});

describe("Plan change — happy path", () => {
  it("selecting a new plan and confirming calls changePlan exactly once with the subscription id and new plan id", async () => {
    const planButton = await openChangePlanModal();

    fireEvent.click(planButton);
    const confirmButton = await screen.findByRole("button", { name: /confirm change/i });
    expect(confirmButton).not.toBeDisabled();

    fireEvent.click(confirmButton);

    await waitFor(() => expect(mockSubChangePlan).toHaveBeenCalledTimes(1));
    expect(mockSubChangePlan).toHaveBeenCalledWith(42, NEW_PLAN.id);
  });

  it("closes the change-plan panel and refetches the subscription after a successful change", async () => {
    const planButton = await openChangePlanModal();
    fireEvent.click(planButton);
    fireEvent.click(await screen.findByRole("button", { name: /confirm change/i }));

    await waitFor(() => expect(mockSubChangePlan).toHaveBeenCalledTimes(1));

    // The panel closes on success -- "Confirm Change" should no longer be present.
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /confirm change/i })).toBeNull();
    });
    // Silent refetch of the subscription after a successful plan change.
    await waitFor(() => expect(mockSubGet).toHaveBeenCalledTimes(2));
  });
});

describe("Plan change — validation", () => {
  it("disables Confirm Change until a new plan is selected, and does not call the API", async () => {
    await openChangePlanModal();

    const confirmButton = await screen.findByRole("button", { name: /confirm change/i });
    expect(confirmButton).toBeDisabled();

    fireEvent.click(confirmButton);

    expect(mockSubChangePlan).not.toHaveBeenCalled();
  });
});

describe("Plan change — confirm gate", () => {
  it("does not call changePlan merely by opening the panel or selecting a plan; only the Confirm Change click does", async () => {
    const trigger = await loadDetailPage();

    fireEvent.click(trigger);
    // Opening the panel loads the available plans, not a plan change.
    await waitFor(() => expect(mockSubListPlans).toHaveBeenCalledTimes(1));
    expect(mockSubChangePlan).not.toHaveBeenCalled();

    const planButton = await screen.findByRole("button", { name: /pro plan/i });
    fireEvent.click(planButton);
    // Selecting a plan is still just local UI state -- no API call yet.
    expect(mockSubChangePlan).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /confirm change/i }));

    await waitFor(() => expect(mockSubChangePlan).toHaveBeenCalledTimes(1));
  });
});

describe("Plan change — failure", () => {
  it("shows 'Failed to change plan' and keeps the panel open when the API call rejects", async () => {
    mockSubChangePlan.mockRejectedValue({});

    const planButton = await openChangePlanModal();
    fireEvent.click(planButton);
    fireEvent.click(await screen.findByRole("button", { name: /confirm change/i }));

    await screen.findByText(/failed to change plan/i);

    // The panel is not dismissed on failure, and no silent refetch happened.
    expect(screen.getByRole("button", { name: /confirm change/i })).toBeInTheDocument();
    expect(mockSubGet).toHaveBeenCalledTimes(1);
  });
});

describe("Action dialogs (shared Modal)", () => {
  async function openDialog(trigger, title) {
    await loadDetailPage();
    fireEvent.click(screen.getByRole("button", { name: trigger }));
    return screen.findByRole("dialog", { name: title });
  }
  const gone = (title) => waitFor(() => expect(screen.queryByRole("dialog", { name: title })).not.toBeInTheDocument());

  it("Change Plan opens as a named dialog and closes after Confirm Change", async () => {
    mockSubChangePlan.mockResolvedValue({});
    const dialog = await openDialog(/change plan/i, "Change Plan");
    fireEvent.click(await within(dialog).findByRole("button", { name: /pro plan/i }));
    fireEvent.click(within(dialog).getByRole("button", { name: /confirm change/i }));
    await waitFor(() => expect(mockSubChangePlan).toHaveBeenCalledWith(42, NEW_PLAN.id));
    await gone("Change Plan");
  });

  it("Generate Invoice calls generateInvoice(subscription.id), closes and navigates to the invoice", async () => {
    mockSubGenerateInvoice.mockResolvedValue({ invoice_id: 900 });
    const dialog = await openDialog(/generate invoice/i, "Generate Invoice");
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /^generate invoice$/i })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: /^generate invoice$/i }));
    await waitFor(() => expect(mockSubGenerateInvoice).toHaveBeenCalledWith(42));
    await gone("Generate Invoice");
    expect(mockNavigate).toHaveBeenCalledWith("/billing/invoices/900");
  });

  it("BUG-55: a trial subscription says it is invoiced early and for which period", async () => {
    await loadDetailPage({ trial_end_date: "2026-12-17" });
    mockSubInvoicePreview.mockResolvedValue({ can_generate: true, early: true, in_trial: true, billing_date: "2026-12-17", period_start: "2026-12-17", period_end: "2027-01-17", total: "200.00" });
    fireEvent.click(screen.getByRole("button", { name: /generate invoice/i }));
    const dialog = await screen.findByRole("dialog", { name: "Generate Invoice" });
    expect(await within(dialog).findByText(/invoices the first billing period early/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/Dec 17, 2026 — Jan 17, 2027/)).toBeInTheDocument();
  });

  it("BUG-55: when nothing can be invoiced the dialog says why and links the existing invoice", async () => {
    await loadDetailPage();
    mockSubInvoicePreview.mockResolvedValue({ can_generate: false, reason: "The current billing period is already invoiced.", latest_invoice: { id: 77, invoice_number: "INV-77" } });
    fireEvent.click(screen.getByRole("button", { name: /generate invoice/i }));
    const dialog = await screen.findByRole("dialog", { name: "Generate Invoice" });
    expect(await within(dialog).findByText(/already invoiced/i)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /^generate invoice$/i })).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: /view invoice INV-77/i }));
    expect(mockNavigate).toHaveBeenCalledWith("/billing/invoices/77");
  });

  it.each([
    ["a skipped answer", () => mockSubGenerateInvoice.mockResolvedValue({ skipped: true, reason: "Not due yet." }), /not due yet/i],
    ["an error", () => mockSubGenerateInvoice.mockRejectedValue({ message: "Server said no" }), /server said no/i],
  ])("BUG-55: %s is shown inside the dialog", async (_name, arrange, text) => {
    await loadDetailPage();
    arrange();
    fireEvent.click(screen.getByRole("button", { name: /generate invoice/i }));
    const dialog = await screen.findByRole("dialog", { name: "Generate Invoice" });
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /^generate invoice$/i })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: /^generate invoice$/i }));
    expect(await within(dialog).findByText(text)).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it.each([
    [{ auto_renew: true, auto_renew_source: "organization" }, "Yes", /Set by Auto-renewal/],
    [{ auto_renew: false, auto_renew_source: "organization" }, "No", /Set by Auto-renewal/],
    [{ auto_renew: false, auto_renew_source: "cancels_at_period_end" }, "No", /Overrides Subscription Settings/],
  ])("BUG-54: auto renew %o", async (over, value, why) => {
    await loadDetailPage(over);
    expect(screen.getByText("Auto Renew").parentElement).toHaveTextContent(value);
    expect(screen.getByText(why)).toBeInTheDocument();
  });

  it("Pause Subscription calls pause(id) and closes", async () => {
    mockSubPause.mockResolvedValue({});
    const dialog = await openDialog(/pause subscription/i, "Pause Subscription");
    fireEvent.click(within(dialog).getByRole("button", { name: /^pause subscription$/i }));
    await waitFor(() => expect(mockSubPause).toHaveBeenCalledWith(SUB_ID));
    expect(mockSubPause).toHaveBeenCalledTimes(1);
    await gone("Pause Subscription");
  });

  it("Cancel Subscription calls cancel(id) and closes", async () => {
    mockSubCancel.mockResolvedValue({});
    const dialog = await openDialog(/cancel subscription/i, "Cancel Subscription");
    fireEvent.click(within(dialog).getByRole("button", { name: /^cancel subscription$/i }));
    await waitFor(() => expect(mockSubCancel).toHaveBeenCalledWith(SUB_ID));
    expect(mockSubCancel).toHaveBeenCalledTimes(1);
    await gone("Cancel Subscription");
  });
});
