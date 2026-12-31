import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import PlanChangePanel from "./PlanChangePanel";
import { platformSelfServiceApi } from "../../service/platformSelfServiceApi";

vi.mock("../../service/platformSelfServiceApi", () => ({
  platformSelfServiceApi: {
    getAvailablePlans: vi.fn(),
    previewPlanChange: vi.fn(),
    commitPlanChange: vi.fn(),
    cancelPlanChange: vi.fn(),
    convertTrialToPaid: vi.fn(),
  },
  invalidateZoikoSubscriptionCache: vi.fn(),
}));

vi.mock("../billing/utils/CurrencyContext", () => ({ getOrgBaseCurrency: () => "",
  useCurrency: () => ({ baseCurrency: "INR", loading: false }),
}));

const PLANS = {
  plans: [
    { id: 1, plan_code: "essentials", plan_name: "Essentials", price_amount: "49.00", currency: "USD", billing_interval: "monthly", max_users: 5, is_current: false },
    { id: 2, plan_code: "professional", plan_name: "Professional", price_amount: "149.00", currency: "USD", billing_interval: "monthly", max_users: 25, is_current: true },
    { id: 3, plan_code: "business", plan_name: "Business", price_amount: "399.00", currency: "USD", billing_interval: "monthly", max_users: 100, is_current: false },
  ],
};
const SUB = { status: "active", plan_code: "professional", price_amount: "149.00", current_period_end: "2026-11-01T00:00:00Z" };

const UPGRADE_PREVIEW = {
  direction: "upgrade",
  blockers: [],
  warnings: [],
  price_impact: { current_price: "149.00", target_price: "399.00", currency: "USD", days_remaining_in_period: 15, estimated_period_delta: "125.00" },
};
const DOWNGRADE_PREVIEW = {
  direction: "downgrade",
  blockers: [],
  warnings: [],
  price_impact: { current_price: "149.00", target_price: "49.00", currency: "USD", days_remaining_in_period: 15, estimated_period_delta: "-50.00" },
};

const originalLocation = window.location;

beforeEach(() => {
  vi.clearAllMocks();
  platformSelfServiceApi.getAvailablePlans.mockResolvedValue(PLANS);
  Object.defineProperty(window, "location", { configurable: true, value: { href: "http://localhost/" } });
});
afterEach(() => {
  Object.defineProperty(window, "location", { configurable: true, value: originalLocation });
});

const renderPanel = (props = {}) => {
  const navigate = vi.fn();
  const onChanged = vi.fn();
  render(<PlanChangePanel subscription={SUB} pendingChange={null} navigate={navigate} onChanged={onChanged} {...props} />);
  return { navigate, onChanged };
};

describe("PlanChangePanel", () => {
  it("offers upgrade and downgrade relative to the current plan", async () => {
    renderPanel();
    expect(await screen.findByRole("button", { name: "Upgrade to Business" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Downgrade to Essentials" })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Downgrade to Professional/ })).toBeDisabled(); // current plan
  });

  it("upgrade shows the prorated charge and sends the user to Stripe Checkout", async () => {
    platformSelfServiceApi.previewPlanChange.mockResolvedValue(UPGRADE_PREVIEW);
    platformSelfServiceApi.commitPlanChange.mockResolvedValue({
      status: "payment_required", mode: "checkout", checkout_url: "https://checkout.stripe.test/c/1", public_token: "tok",
    });
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Upgrade to Business" }));
    expect(await screen.findByText(/Pay \$125\.00 USD today/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Pay & upgrade/ }));

    await waitFor(() => expect(window.location.href).toBe("https://checkout.stripe.test/c/1"));
    expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalledWith({ targetPlanId: 3, confirmImmediate: false });
  });

  describe("change-plan dialog", () => {
    const NO_CHARGE_UPGRADE = { ...UPGRADE_PREVIEW, price_impact: { ...UPGRADE_PREVIEW.price_impact, estimated_period_delta: "0.00" } };

    it("opens as 'Change to <plan>', previews, and Upgrade now commits then closes", async () => {
      platformSelfServiceApi.previewPlanChange.mockResolvedValue(NO_CHARGE_UPGRADE);
      platformSelfServiceApi.commitPlanChange.mockResolvedValue({ status: "applied" });
      const { onChanged } = renderPanel();

      fireEvent.click(await screen.findByRole("button", { name: "Upgrade to Business" }));
      const dialog = await screen.findByRole("dialog", { name: "Change to Business" });
      expect(platformSelfServiceApi.previewPlanChange).toHaveBeenCalledWith(3);

      fireEvent.click(await within(dialog).findByRole("button", { name: /Upgrade now/ }));
      await waitFor(() =>
        expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalledWith({ targetPlanId: 3, confirmImmediate: false })
      );
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(onChanged).toHaveBeenCalled();
    });

    it("Not now closes without committing", async () => {
      platformSelfServiceApi.previewPlanChange.mockResolvedValue(DOWNGRADE_PREVIEW);
      renderPanel();

      fireEvent.click(await screen.findByRole("button", { name: "Downgrade to Essentials" }));
      const dialog = await screen.findByRole("dialog", { name: "Change to Essentials" });
      fireEvent.click(within(dialog).getByRole("button", { name: "Not now" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(platformSelfServiceApi.commitPlanChange).not.toHaveBeenCalled();
    });

    it("Esc and the close button do not dismiss it while the change is submitting", async () => {
      let resolveCommit;
      platformSelfServiceApi.previewPlanChange.mockResolvedValue(NO_CHARGE_UPGRADE);
      platformSelfServiceApi.commitPlanChange.mockReturnValue(new Promise((r) => { resolveCommit = r; }));
      renderPanel();

      fireEvent.click(await screen.findByRole("button", { name: "Upgrade to Business" }));
      const dialog = await screen.findByRole("dialog", { name: "Change to Business" });
      fireEvent.click(await within(dialog).findByRole("button", { name: /Upgrade now/ }));
      await waitFor(() => expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalled());

      fireEvent.keyDown(document, { key: "Escape" });
      fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
      expect(screen.getByRole("dialog", { name: "Change to Business" })).toBeInTheDocument();

      resolveCommit({ status: "applied" });
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    });
  });

  it("\"Not now\" is disabled while the change is submitting, so it can't close the dialog mid-payment", async () => {
    let resolveCommit;
    // An upgrade with nothing to pay today: confirming commits directly.
    platformSelfServiceApi.previewPlanChange.mockResolvedValue({ ...UPGRADE_PREVIEW, price_impact: { ...UPGRADE_PREVIEW.price_impact, estimated_period_delta: "0.00" } });
    platformSelfServiceApi.commitPlanChange.mockReturnValue(new Promise((r) => { resolveCommit = r; }));
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Upgrade to Business" }));
    const dialog = await screen.findByRole("dialog", { name: "Change to Business" });
    fireEvent.click(await within(dialog).findByRole("button", { name: /Upgrade now/ }));
    await waitFor(() => expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalled());

    const notNow = within(dialog).getByRole("button", { name: "Not now" });
    expect(notNow).toBeDisabled();
    fireEvent.click(notNow);
    expect(screen.getByRole("dialog", { name: "Change to Business" })).toBeInTheDocument();

    resolveCommit({ status: "applied" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("upgrade falls back to the invoice page when Stripe checkout is unavailable", async () => {
    platformSelfServiceApi.previewPlanChange.mockResolvedValue(UPGRADE_PREVIEW);
    platformSelfServiceApi.commitPlanChange.mockResolvedValue({ status: "payment_required", mode: "invoice_due", public_token: "tok_inv" });
    const { navigate } = renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Upgrade to Business" }));
    fireEvent.click(await screen.findByRole("button", { name: /Pay & upgrade/ }));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/platform-invoice/tok_inv"));
  });

  it("downgrade defaults to the next renewal and shows the confirmation", async () => {
    platformSelfServiceApi.previewPlanChange.mockResolvedValue(DOWNGRADE_PREVIEW);
    platformSelfServiceApi.commitPlanChange.mockResolvedValue({ status: "scheduled", effective_at: "2026-11-01T00:00:00Z" });
    const { onChanged } = renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Downgrade to Essentials" }));
    // "Schedule downgrade" is also the label while the preview is still
    // loading, when the button is disabled -- clicking it then is a no-op, so
    // under a loaded CI run the click could land before the preview resolved.
    const scheduleButton = await screen.findByRole("button", { name: /Schedule downgrade/ });
    await waitFor(() => expect(scheduleButton).toBeEnabled());
    fireEvent.click(scheduleButton);

    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalledWith({ targetPlanId: 1, confirmImmediate: false });
    expect(await screen.findByText(/Your plan will change to Essentials/)).toBeInTheDocument();
  });

  it("blocks an immediate downgrade when the compatibility checklist has blockers", async () => {
    platformSelfServiceApi.previewPlanChange.mockResolvedValue({
      ...DOWNGRADE_PREVIEW,
      blockers: [{ check_id: "internal_users_vs_max_users", label: "Internal users", detail: "12 users exceed the 5 allowed." }],
    });
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Downgrade to Essentials" }));
    expect(await screen.findByText(/12 users exceed the 5 allowed/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Right now/ })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /next renewal/ })).toBeChecked();
  });

  it("shows a scheduled downgrade and lets the org cancel it", async () => {
    platformSelfServiceApi.cancelPlanChange.mockResolvedValue({ status: "cancelled" });
    const { onChanged } = renderPanel({
      subscription: { ...SUB, status: "scheduled_change" },
      pendingChange: { id: 7, direction: "downgrade", status: "scheduled", to_plan_name: "Essentials", effective_at: "2026-11-01T00:00:00Z" },
    });

    expect(await screen.findByText("Downgrade scheduled")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep my current plan" }));
    await waitFor(() => expect(platformSelfServiceApi.cancelPlanChange).toHaveBeenCalledWith(7));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("keeps other plans selectable while a downgrade is scheduled, and marks the scheduled one", async () => {
    // The user's case: on Business, Essentials scheduled — Professional and
    // Essentials used to be disabled until the schedule was cancelled.
    const business = {
      plans: PLANS.plans.map((p) => ({ ...p, is_current: p.plan_code === "business" })),
    };
    platformSelfServiceApi.getAvailablePlans.mockResolvedValue(business);
    platformSelfServiceApi.previewPlanChange.mockResolvedValue({ ...DOWNGRADE_PREVIEW, renewal_at: "2026-11-05T00:00:00Z" });
    platformSelfServiceApi.commitPlanChange.mockResolvedValue({ status: "scheduled", effective_at: "2026-11-05T00:00:00Z" });
    renderPanel({
      subscription: { ...SUB, status: "scheduled_change", plan_code: "business", price_amount: "399.00", current_period_end: null },
      pendingChange: { id: 7, direction: "downgrade", status: "scheduled", to_plan_id: 1, to_plan_name: "Essentials", effective_at: "2026-11-05T00:00:00Z" },
    });

    const scheduled = await screen.findByRole("button", { name: /essentials is already scheduled/i });
    expect(scheduled).toBeDisabled();
    expect(screen.queryByText(/cancel the scheduled downgrade first/i)).not.toBeInTheDocument();

    const professional = screen.getByRole("button", { name: /downgrade to professional/i });
    expect(professional).toBeEnabled();
    fireEvent.click(professional);
    expect(await screen.findByText(/replaces your scheduled move to/i)).toBeInTheDocument();
    // The renewal date comes from the server when current_period_end is empty.
    const until = screen.getByText(/keep everything you have until/i);
    expect(until.textContent).toMatch(/2026/);
    expect(until.textContent).not.toMatch(/until —/);

    fireEvent.click(screen.getByRole("button", { name: /schedule downgrade/i }));
    await waitFor(() =>
      expect(platformSelfServiceApi.commitPlanChange).toHaveBeenCalledWith({ targetPlanId: 2, confirmImmediate: false })
    );
  });

  it("shows an upgrade awaiting payment with a pay action", async () => {
    const { navigate } = renderPanel({
      pendingChange: { id: 8, direction: "upgrade", status: "pending", to_plan_name: "Business", invoice_public_token: "tok_pay", amount_due: "125.00", currency: "USD" },
    });

    expect(await screen.findByText(/Upgrade to Business awaiting payment/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Complete payment" }));
    expect(navigate).toHaveBeenCalledWith("/platform-invoice/tok_pay/checkout");
  });

  it("still shows the standard plans when live prices can't be loaded, without letting them be bought", async () => {
    platformSelfServiceApi.getAvailablePlans.mockRejectedValue(new Error("nope"));
    renderPanel();
    expect(await screen.findByText(/Live prices couldn't be loaded/)).toBeInTheDocument();
    for (const name of ["Essentials", "Professional", "Business", "Enterprise"]) {
      expect(screen.getByTestId(`plan-card-${name.toLowerCase()}`)).toHaveTextContent(name);
    }
    for (const btn of screen.getAllByRole("button", { name: /(upgrade|downgrade) to/i })) expect(btn).toBeDisabled();
  });

  it("each plan card lists its limits and included features", async () => {
    renderPanel();
    const business = await screen.findByTestId("plan-card-business");
    expect(business).toHaveTextContent("10,000 invoices / month");
    expect(business).toHaveTextContent("Dunning & collections");
    expect(screen.getByTestId("plan-card-enterprise")).toHaveTextContent("Custom");
  });

  describe("during a free trial", () => {
    const TRIAL_SUB = { status: "trialing", plan_code: "essentials", price_amount: "49.00" };

    it("offers every plan, including Professional and Business, to pay for", async () => {
      renderPanel({ subscription: TRIAL_SUB, trial: true });
      expect(await screen.findByText("Choose a Plan & Pay")).toBeInTheDocument();
      for (const name of ["Essentials", "Professional", "Business"]) {
        expect(screen.getByRole("button", { name: `Pay for ${name}` })).toBeEnabled();
      }
    });

    it("pays for the chosen plan through Stripe Checkout without a preview call", async () => {
      platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({
        status: "payment_required", mode: "checkout", checkout_url: "https://checkout.stripe.test/c/9",
      });
      renderPanel({ subscription: TRIAL_SUB, trial: true });

      fireEvent.click(await screen.findByRole("button", { name: "Pay for Business" }));
      expect(await screen.findByText(/Pay \$399\.00 USD today/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Pay & activate/ }));

      await waitFor(() => expect(window.location.href).toBe("https://checkout.stripe.test/c/9"));
      expect(platformSelfServiceApi.convertTrialToPaid).toHaveBeenCalledWith({ payment_method: "card", plan_id: 3 });
      expect(platformSelfServiceApi.previewPlanChange).not.toHaveBeenCalled();
    });

    it("falls back to the invoice page when checkout isn't available", async () => {
      platformSelfServiceApi.convertTrialToPaid.mockResolvedValue({ status: "payment_required", mode: "invoice_due", public_token: "tok_t" });
      const { navigate } = renderPanel({ subscription: TRIAL_SUB, trial: true });
      fireEvent.click(await screen.findByRole("button", { name: "Pay for Professional" }));
      fireEvent.click(await screen.findByRole("button", { name: /Pay & activate/ }));
      await waitFor(() => expect(navigate).toHaveBeenCalledWith("/platform-invoice/tok_t"));
    });
  });
});

describe("PlanChangePanel without a subscription", () => {
  it("still shows every plan, explains why it can't be bought, and offers no misleading Downgrade", async () => {
    platformSelfServiceApi.getAvailablePlans.mockResolvedValue({ plans: [
      { id: 1, plan_code: "essentials", plan_name: "Essentials", price_amount: "49.00", currency: "USD", billing_interval: "monthly", max_users: 5, is_current: false },
      { id: 2, plan_code: "professional", plan_name: "Professional", price_amount: "149.00", currency: "USD", billing_interval: "monthly", max_users: 25, is_current: false },
    ] });
    render(<PlanChangePanel subscription={null} pendingChange={null} navigate={vi.fn()} title="Plans & Pricing"
      unavailableNote="Your free trial has already been used." />);
    expect(await screen.findByText("Plans & Pricing")).toBeInTheDocument();
    expect(screen.getByText("Your free trial has already been used.")).toBeInTheDocument();
    expect(screen.getByTestId("plan-card-professional")).toHaveTextContent("$149");
    const btn = screen.getByRole("button", { name: /choose professional/i });
    expect(btn).toBeDisabled();
    expect(screen.queryByText(/downgrade/i)).toBeNull();
  });

  it("BUG-01: labels plan prices with their billing currency when the org uses another currency", async () => {
    renderPanel();
    const card = await screen.findByTestId("plan-card-business");
    expect(within(card).getByText(/\$399\.00/)).toBeInTheDocument();
    expect(within(card).getByText(/USD \/ month/)).toBeInTheDocument();
    const note = screen.getByTestId("plan-currency-note");
    expect(note).toHaveTextContent("These are Zoiko's prices to you, charged in USD");
    expect(note).toHaveTextContent("They do not change the currency your customers pay in (INR)");
  });
});

describe("a contract customer", () => {
  it("has no plan-change buttons, only who to contact", async () => {
    renderPanel({ subscription: { status: "active", plan_code: "enterprise", price_amount: null }, contract: true });
    await screen.findByTestId("plan-card-business");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Your plan is agreed in a contract. Contact your Zoiko representative to change it.")).toBeInTheDocument();
    expect(screen.getAllByText("Contact your Zoiko representative")).toHaveLength(4);
    expect(within(screen.getByTestId("plan-card-enterprise")).getByText("Current plan")).toBeInTheDocument();
  });

  it("has none while on a trial of a contract plan either", async () => {
    renderPanel({ subscription: { status: "trialing", plan_code: "enterprise" }, trial: true, contract: true });
    await screen.findByTestId("plan-card-business");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("can still keep the contract when a downgrade was scheduled earlier", async () => {
    renderPanel({ contract: true, pendingChange: { id: 4, status: "scheduled", to_plan_id: 1, to_plan_name: "Essentials", effective_at: "2026-11-01T00:00:00Z" } });
    expect(await screen.findByRole("button", { name: "Keep my current plan" })).toBeEnabled();
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByText(/pick a different plan/)).toBeNull();
  });
});

describe("BUG-71 plan grid", () => {
  it("uses three columns for two plans plus Enterprise, leaving no empty fourth column", async () => {
    platformSelfServiceApi.getAvailablePlans.mockResolvedValue({ plans: PLANS.plans.slice(1) });
    renderPanel();
    const grid = await screen.findByTestId("plan-cards-grid");
    expect(grid.children).toHaveLength(3);
    expect(grid.className).toContain("lg:grid-cols-3");
    expect(grid.className).not.toContain("grid-cols-4");
  });

  it("keeps four columns when there are four cards", async () => {
    renderPanel();
    const grid = await screen.findByTestId("plan-cards-grid");
    expect(grid.children).toHaveLength(4);
    expect(grid.className).toContain("xl:grid-cols-4");
  });
});
