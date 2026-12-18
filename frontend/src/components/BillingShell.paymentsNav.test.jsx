import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

/* R3-8: Org Admin sidebar groups Accounting Export, Stripe (merged) and Payout Reconciliation under
 * "Payments & Integrations". org_admin sees the group; billing_admin sees no Org Admin footer, as today. */

vi.setConfig({ testTimeout: 30000 });
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, email: "a@x.test" }, logout: vi.fn() }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false, loading: false, error: null }) }));
vi.mock("./useSubscriptionLock", () => ({ default: () => ({ checking: false, locked: false }), SUBSCRIPTION_PAGE: "/billing/subscription" }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {},
}));

import { FOOTER_NAV_ITEMS, SidebarContent } from "./BillingShell";

afterEach(() => cleanup());
const side = (role, path = "/organization-admin/dashboard") =>
  render(<MemoryRouter initialEntries={[path]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);

describe("Org Admin sidebar: Payments & Integrations (R3-8)", () => {
  it("the footer data has one group with the three screens and no loose duplicates", () => {
    const group = FOOTER_NAV_ITEMS.find((i) => i.label === "Payments & Integrations");
    expect(group.children.map((c) => [c.label, c.href])).toEqual([
      ["Accounting Export", "/organization-admin/accounting-export"],
      ["Stripe", "/organization-admin/stripe-onboarding"],
      ["Payout Reconciliation", "/organization-admin/payout-reconciliation"],
    ]);
    const loose = FOOTER_NAV_ITEMS.map((i) => i.label);
    expect(loose).not.toContain("Accounting Export");
    expect(loose).not.toContain("Stripe Onboarding");
    expect(loose).not.toContain("Payout Reconciliation");
  });

  it("org_admin sees the group, collapsed until opened, then the three links", () => {
    side("org_admin");
    const btn = screen.getByRole("button", { name: /Payments & Integrations/ });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: /Accounting Export/ })).toBeNull();
    fireEvent.click(btn);
    expect(screen.getByRole("link", { name: /Accounting Export/ })).toHaveAttribute("href", "/organization-admin/accounting-export");
    expect(screen.getByRole("link", { name: /^Stripe$/ })).toHaveAttribute("href", "/organization-admin/stripe-onboarding");
    expect(screen.getByRole("link", { name: /Payout Reconciliation/ })).toHaveAttribute("href", "/organization-admin/payout-reconciliation");
    expect(screen.getByRole("link", { name: /User Management/ })).toBeInTheDocument();
  });

  it("opens by itself on one of its pages", () => {
    side("org_admin", "/organization-admin/stripe-onboarding");
    expect(screen.getByRole("button", { name: /Payments & Integrations/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: /^Stripe$/ })).toBeInTheDocument();
  });

  it("there is one Stripe entry in the whole org admin sidebar (the Billing Payments one is gone)", () => {
    side("org_admin", "/organization-admin/stripe-onboarding");
    expect(screen.getAllByRole("link", { name: /stripe/i })).toHaveLength(1);
    cleanup();
    side("org_admin", "/billing/payments");
    fireEvent.click(screen.getByRole("button", { name: /^Payments$/ }));
    expect(screen.queryByRole("link", { name: /Stripe Connect/ })).toBeNull();
  });

  it("billing_admin gets one Stripe entry under Payments (same screen); org_admin does not get a second one", () => {
    const openPayments = () => {
      const b = screen.getByRole("button", { name: /^Payments$/ });
      if (b.getAttribute("aria-expanded") !== "true") fireEvent.click(b);
      expect(screen.getByRole("button", { name: /^Payments$/ })).toHaveAttribute("aria-expanded", "true");
      expect(screen.getByRole("link", { name: /Payment List/ })).toBeInTheDocument();
    };
    side("billing_admin", "/billing/payments");
    openPayments();
    expect(screen.getByRole("link", { name: /^Stripe$/ })).toHaveAttribute("href", "/organization-admin/stripe-onboarding");
    cleanup();
    side("org_admin", "/billing/payments");
    openPayments();
    expect(screen.queryByRole("link", { name: /^Stripe$/ })).toBeNull();
  });

  it("billing_admin sees none of the Org Admin entries, as before", () => {
    side("billing_admin", "/billing/payments");
    expect(screen.queryByRole("button", { name: /Payments & Integrations/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /Accounting Export/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /User Management/ })).toBeNull();
  });
});

describe("Finance Approver sidebar (15 Dec 2026)", () => {
  it("has accounting export and payout reconciliation, and no Stripe or user management", () => {
    side("finance_approver", "/billing");
    fireEvent.click(screen.getByRole("button", { name: /Payments & Integrations/ }));
    expect(screen.getByRole("link", { name: /Accounting Export/ })).toHaveAttribute("href", "/organization-admin/accounting-export");
    expect(screen.getByRole("link", { name: /Payout Reconciliation/ })).toHaveAttribute("href", "/organization-admin/payout-reconciliation");
    expect(screen.queryByRole("link", { name: /^Stripe$/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /User Management/ })).toBeNull();
  });
});
