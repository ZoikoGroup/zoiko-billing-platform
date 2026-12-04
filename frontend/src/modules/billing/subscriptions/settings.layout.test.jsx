import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";

// Subscription Settings layout: four sections, a live number preview, a read-only grace period,
// invalid values block Save, the payload sends only the page's own settings, and a failed load
// shows an error instead of editable defaults.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../../service/billingService", () => ({ settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) } }));

import SubscriptionSettingsPage, { numberPreview, firstBillExample } from "./settings";

const SAVED = {
  grace_period_days: 5,
  default_trial_days: 14,
  subscription_extra_settings: { _settings_version: 2, default_subscription_prefix: "MEM-", default_trial_days: "7", enable_trials: true },
};

beforeEach(() => { vi.clearAllMocks(); m.get.mockResolvedValue(SAVED); m.update.mockResolvedValue({}); });
afterEach(() => cleanup());

const save = () => screen.getByRole("button", { name: /save changes/i });

describe("Subscription Settings layout", () => {
  it("groups the settings into four sections with an intro", async () => {
    render(<SubscriptionSettingsPage />);
    await screen.findByLabelText("Subscription number prefix");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent))
      .toEqual(["Subscription numbering", "Plans and free trials", "Renewals, changes and cancellations", "New subscription requirements"]);
    expect(screen.getByText(/apply to/i)).toBeInTheDocument();
    expect(save()).toBeDisabled();                                   // nothing changed yet
  });

  it("previews the next subscription number as the server builds it", async () => {
    render(<SubscriptionSettingsPage />);
    await screen.findByLabelText("Subscription number prefix");
    expect(screen.getByTestId("number-preview")).toHaveTextContent("MEM-00001");
    fireEvent.change(screen.getByLabelText("Subscription number format"), { target: { value: "{PREFIX}2026-{NUMBER}" } });
    expect(screen.getByTestId("number-preview")).toHaveTextContent("MEM-2026-00001");
    expect(numberPreview({ default_subscription_prefix: "", subscription_number_format: "" })).toBe("SUB-00001");
    expect(firstBillExample(14)).toBe("15 March");
  });

  it("shows the grace period read-only with a link to where it is edited", async () => {
    render(<SubscriptionSettingsPage />);
    await screen.findByLabelText("Subscription number prefix");
    expect(screen.getByText("5 days")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /change in billing settings/i })).toHaveAttribute("href", "/billing/settings");
    expect(screen.getByRole("link", { name: /pricing settings/i })).toHaveAttribute("href", "/billing/pricing/settings");
  });

  it("a format without {NUMBER}, a long prefix or bad trial days block Save", async () => {
    render(<SubscriptionSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Subscription number format"), { target: { value: "SUB-FIXED" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/must contain \{NUMBER\}/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Subscription number format"), { target: { value: "{PREFIX}{NUMBER}" } });
    fireEvent.change(screen.getByLabelText("Subscription number prefix"), { target: { value: "X".repeat(21) } });
    expect(screen.getByRole("alert")).toHaveTextContent(/20 characters/);
    expect(save()).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Subscription number prefix"), { target: { value: "MEM-" } });
    fireEvent.change(screen.getByLabelText("Default trial days"), { target: { value: "400" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 365/);
    expect(save()).toBeDisabled();
    // Turning trials off disables the trial field and its check.
    fireEvent.change(screen.getByLabelText("Enable Trials"), { target: { value: "false" } });
    expect(screen.getByLabelText("Default trial days")).toBeDisabled();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(save()).toBeEnabled();
  });

  it("saves the page's settings to the subscription blob only", async () => {
    render(<SubscriptionSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Default trial days"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Default Cancellation Policy"), { target: { value: "end_of_period" } });
    fireEvent.change(screen.getByLabelText("Default terms and conditions"), { target: { value: "  Cancel any time.  " } });
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalledTimes(1));
    const sent = m.update.mock.calls[0][0];
    expect(Object.keys(sent)).toEqual(["subscription_extra_settings"]);
    expect(sent.subscription_extra_settings).toEqual({
      auto_generate_subscription_number: true,
      default_subscription_prefix: "MEM-",
      subscription_number_format: "{PREFIX}{NUMBER}",
      default_billing_period: "monthly",
      enable_trials: true,
      default_trial_days: 30,
      enable_auto_renewal: true,
      default_cancellation_policy: "end_of_period",
      prorate_on_change: false,
      prorate_on_cancel: false,
      billing_cycle_alignment: "anniversary",
      require_payment_method: false,
      default_terms_and_conditions: "Cancel any time.",
    });
  });

  it("asks before Refresh discards unsaved edits", async () => {
    render(<SubscriptionSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Subscription number prefix"), { target: { value: "ZZ-" } });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    expect(screen.getByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(m.get).toHaveBeenCalledTimes(1);
  });

  it("a failed load shows an error with retry, not editable defaults", async () => {
    m.get.mockRejectedValue(new Error("Network down"));
    render(<SubscriptionSettingsPage />);
    expect(await screen.findByText("Couldn't load subscription settings")).toBeInTheDocument();
    expect(screen.queryByLabelText("Subscription number prefix")).toBeNull();
    expect(screen.queryByRole("button", { name: /save changes/i })).toBeNull();
  });
});
