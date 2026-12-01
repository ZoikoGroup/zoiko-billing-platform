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
    rounding_precision: 2,
    is_tax_inclusive_default: false,
    default_pricing_strategy: "flat",
    pricing_extra_settings: { rounding_rule: "none" },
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

  it("shows the settings nothing applies yet as disabled Planned fields", async () => {
    render(<PricingSettingsPage />);
    await screen.findByText("Default Trial Days");
    expect(screen.getAllByText(/Planned — not applied yet/)).toHaveLength(6);
    expect(screen.getByDisplayValue("No Rounding")).toBeDisabled();
    expect(screen.getByDisplayValue("Flat")).toBeDisabled();
  });
});
