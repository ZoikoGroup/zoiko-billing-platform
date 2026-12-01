import { describe, it, expect, vi, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Subscription / Payments settings saved before their rules were enforced
// (no _settings_version) show a one-time "Review your settings" banner, and
// Save stays enabled so the admin can confirm them without editing.

const m = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
vi.mock("../../service/billingService", () => ({
  settingsApi: { get: (...a) => m.get(...a), update: (...a) => m.update(...a) },
}));
vi.mock("./utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));

import SubscriptionSettingsPage from "./subscriptions/settings";
import PaymentSettingsPage from "./payments/settings";

afterEach(() => { cleanup(); vi.clearAllMocks(); });
const save = () => screen.getByRole("button", { name: /save changes/i });

describe.each([
  ["Subscriptions", SubscriptionSettingsPage, "subscription_extra_settings", { require_payment_method: true }],
  ["Payments", PaymentSettingsPage, "payment_extra_settings", { refund_policy: "within_30_days" }],
])("%s settings review banner", (_name, Page, blob, legacy) => {
  it("shows for values saved before the change and goes away after saving", async () => {
    m.get.mockResolvedValue({ default_currency: "USD", [blob]: legacy });
    m.update.mockResolvedValue({});
    render(<MemoryRouter><Page /></MemoryRouter>);
    expect(await screen.findByText("Review your settings")).toBeInTheDocument();
    expect(save()).toBeEnabled();
    fireEvent.click(save());
    await waitFor(() => expect(m.update).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText("Review your settings")).toBeNull());
  });

  it("does not show once reviewed, or when nothing was ever saved", async () => {
    m.get.mockResolvedValue({ default_currency: "USD", [blob]: { ...legacy, _settings_version: 2 } });
    render(<MemoryRouter><Page /></MemoryRouter>);
    await screen.findByRole("button", { name: /save changes/i });
    expect(screen.queryByText("Review your settings")).toBeNull();
    cleanup();
    m.get.mockResolvedValue({ default_currency: "USD", [blob]: {} });
    render(<MemoryRouter><Page /></MemoryRouter>);
    await screen.findByRole("button", { name: /save changes/i });
    expect(screen.queryByText("Review your settings")).toBeNull();
  });
});
