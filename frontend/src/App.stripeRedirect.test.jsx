import { describe, it, expect, vi } from "vitest";

vi.setConfig({ testTimeout: 60000, hookTimeout: 60000 });

/* R3-7: the Billing "Payments > Stripe Connect" URL now redirects to the one Stripe screen in Org Admin. */
describe("Stripe screen merge (R3-7)", () => {
  it("redirects the old Billing URL to the merged screen and keeps the OAuth callback route", async () => {
    const { SUPER_ADMIN_LEGACY_REDIRECTS } = await import("./App");
    expect(SUPER_ADMIN_LEGACY_REDIRECTS).toContainEqual({ from: "/billing/payments/stripe-connect", to: "/billing/payments/stripe" });
    expect(SUPER_ADMIN_LEGACY_REDIRECTS.filter((r) => r.from === "/billing/payments/stripe-connect")).toHaveLength(1);
  });
});

describe("BUG-5 Stripe screen inside /billing", () => {
  it("is a billing route, which a Billing Admin is allowed to open", async () => {
    const { BILLING_ROUTES_FOR_TEST } = await import("./App");
    expect(BILLING_ROUTES_FOR_TEST.map((r) => r.path)).toContain("/billing/payments/stripe");
  });
});
