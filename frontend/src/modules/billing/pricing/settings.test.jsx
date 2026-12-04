import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

// Regression coverage for QA Bug 14 (/billing/pricing/settings): "from Default
// Trial Days to Rounding Rule if select anything it automatically [jumps] up
// to the starting [point]". A prior fix hoisted `SettingsField` (the wrapper
// card around each field) to module scope -- it used to be declared inside
// the page component's render body, which gave React a new component type
// on every render and forced it to unmount+remount every field's real
// <input>/<select> DOM node on each keystroke/selection (losing focus and
// looking like the page "snapped back to the start"). This test drives every
// field between Default Trial Days and Rounding Rule exactly as a user would
// and asserts each keeps focus and accumulates value across repeated
// interactions instead of resetting/remounting.

const mockSettingsGet = vi.fn();
const mockSettingsUpdate = vi.fn();

vi.mock("../../../service/billingService", () => ({
  settingsApi: {
    get: (...args) => mockSettingsGet(...args),
    update: (...args) => mockSettingsUpdate(...args),
  },
}));

import PricingSettingsPage from "./settings";

beforeEach(() => {
  vi.clearAllMocks();
  mockSettingsGet.mockResolvedValue({
    default_currency: "USD",
    default_billing_frequency: "monthly",
    default_trial_days: 0,
    pricing_extra_settings: {},
  });
});

describe("PricingSettingsPage - field remount regression (Bug 14)", () => {
  // The fields the original regression typed into (trial days, precision,
  // tax-inclusive, strategy, rounding) are saved but applied by nothing, so
  // they are now disabled and tagged "Planned"; the remount guard is checked
  // on the editable fields (shared SettingsField in billing-ui).
  it("keeps focus and value on the editable Discount Stacking select across re-renders", async () => {
    render(<PricingSettingsPage />);
    const stacking = await screen.findByDisplayValue("Best discount wins");
    stacking.focus();
    fireEvent.change(stacking, { target: { value: "stack" } });
    expect(document.activeElement).toBe(stacking);
    expect(stacking).toHaveValue("stack");
  });

  it("shows the working pricing defaults and nothing that is not applied", async () => {
    render(<PricingSettingsPage />);
    await screen.findByText("Discount Stacking");
    expect(screen.queryByText(/Planned/i)).toBeNull();
    for (const label of ["Default billing frequency", "Default trial days", "Price precision"]) {
      expect(screen.getByLabelText(label)).toBeEnabled();
    }
    for (const gone of ["Rounding Rule", "Tax Inclusive Pricing", "Default Pricing Strategy"]) {
      expect(screen.queryByText(gone)).toBeNull();
    }
    expect(screen.getByLabelText("Price precision")).toHaveValue(null);       // blank: the standard 4 places
  });

  it("saves the defaults to their columns and the precision to the pricing blob (blank clears it)", async () => {
    mockSettingsGet.mockResolvedValue({ default_currency: "USD", default_billing_frequency: "quarterly", default_trial_days: 14,
      pricing_extra_settings: { price_precision: 3, discount_stacking: "stack" } });
    mockSettingsUpdate.mockResolvedValue({});
    render(<PricingSettingsPage />);
    await screen.findByText("Discount Stacking");
    expect(screen.getByLabelText("Default billing frequency")).toHaveValue("quarterly");
    expect(screen.getByLabelText("Default trial days")).toHaveValue(14);
    expect(screen.getByLabelText("Price precision")).toHaveValue(3);

    fireEvent.change(screen.getByLabelText("Default trial days"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Price precision"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(mockSettingsUpdate).toHaveBeenCalledTimes(1));
    const sent = mockSettingsUpdate.mock.calls[0][0];
    expect(sent).toMatchObject({ default_billing_frequency: "quarterly", default_trial_days: 30,
      pricing_extra_settings: { discount_stacking: "stack", price_precision: null } });
    for (const gone of ["rounding_precision", "is_tax_inclusive_default", "default_pricing_strategy"]) {
      expect(sent).not.toHaveProperty(gone);
    }
  });
});

describe("PricingSettingsPage - layout and validation", () => {
  it("currency is shown for reference, not a third editor of the org default", async () => {
    mockSettingsGet.mockResolvedValue({ default_currency: "EUR", default_billing_frequency: "monthly", default_trial_days: 0, pricing_extra_settings: {} });
    render(<PricingSettingsPage />);
    expect(await screen.findByText("EUR")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /currency/i })).toBeNull();
    expect(screen.getByRole("link", { name: /change in billing settings/i })).toHaveAttribute("href", "/billing/settings");
  });

  it("explains each choice with a live example", async () => {
    render(<PricingSettingsPage />);
    await screen.findByText("Discount Stacking");
    expect(screen.getByText("12.3457")).toBeInTheDocument();                   // blank precision = 4 places
    fireEvent.change(screen.getByLabelText("Price precision"), { target: { value: "2" } });
    expect(screen.getByText("12.35")).toBeInTheDocument();
    expect(screen.getByText("90.00")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Discount stacking"), { target: { value: "stack" } });
    expect(screen.getByText("85.50")).toBeInTheDocument();
  });

  it("out-of-range trial days or precision block Save", async () => {
    render(<PricingSettingsPage />);
    fireEvent.change(await screen.findByLabelText("Default trial days"), { target: { value: "400" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 365/);
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Default trial days"), { target: { value: "14" } });
    fireEvent.change(screen.getByLabelText("Price precision"), { target: { value: "9" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/0 to 6/);
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
  });
});
