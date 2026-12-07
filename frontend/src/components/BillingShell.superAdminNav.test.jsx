import { describe, it, expect } from "vitest";
import { SUPER_ADMIN_NAV_SECTIONS } from "./BillingShell";

const entries = (user) =>
  SUPER_ADMIN_NAV_SECTIONS.filter((s) => !s.visibleTo || s.visibleTo(user))
    .flatMap((s) => s.items.filter((i) => !i.visibleTo || i.visibleTo(user)))
    .map((i) => i.label);

const sections = (user) =>
  SUPER_ADMIN_NAV_SECTIONS.filter((s) => !s.visibleTo || s.visibleTo(user)).map((s) => s.label);

const ROLES = ["platform_administrator", "support_operator", "security_operator", "reliability_operator", "auditor",
  "finance_readonly", "tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"];
const TAX_ENTRIES = ["Tax Control Center", "Tenant Approvals", "Compliance Dashboard", "Certification & Release"];

// D6 (decision 2026-12-02): who sees each "Tax & Compliance" entry.
const EXPECTED = {
  "Tax Control Center": ["tax_reviewer", "tax_publisher"],
  "Tenant Approvals": ["tenant_tax_approver"],
  "Compliance Dashboard": ["tenant_tax_approver", "tax_publisher", "auditor"],
  "Certification & Release": ["release_signatory", "tax_publisher", "auditor"],
};

describe("Super Admin nav: Webhook Inbox", () => {
  it("is visible only to reliability_operator", () => {
    expect(entries({ platform_role: "reliability_operator" })).toContain("Webhook Inbox");
    for (const role of ROLES.filter((r) => r !== "reliability_operator").concat([null])) {
      expect(entries({ platform_role: role })).not.toContain("Webhook Inbox");
    }
  });
});

describe("Super Admin nav: Tax & Compliance (D6)", () => {
  it("renames the Tax group", () => {
    expect(SUPER_ADMIN_NAV_SECTIONS.map((s) => s.label)).toContain("Tax & Compliance");
    expect(SUPER_ADMIN_NAV_SECTIONS.map((s) => s.label)).not.toContain("Tax");
  });

  it.each(ROLES)("%s sees only its own entries", (role) => {
    const seen = entries({ platform_role: role }).filter((l) => TAX_ENTRIES.includes(l));
    const expected = TAX_ENTRIES.filter((l) => EXPECTED[l].includes(role));
    expect(seen).toEqual(expected);
  });

  it("shows the group only to roles that have at least one entry", () => {
    for (const role of ROLES) {
      const hasAny = TAX_ENTRIES.some((l) => EXPECTED[l].includes(role));
      expect(sections({ platform_role: role }).includes("Tax & Compliance")).toBe(hasAny);
    }
    expect(sections({ platform_role: null })).not.toContain("Tax & Compliance");
  });

  it("platform_administrator gets none of the tax entries by default", () => {
    expect(entries({ platform_role: "platform_administrator" }).filter((l) => TAX_ENTRIES.includes(l))).toEqual([]);
  });
});

describe("Super Admin nav: Platform Roles (R2-1)", () => {
  it("is visible only to platform_administrator", () => {
    expect(entries({ platform_role: "platform_administrator" })).toContain("Platform Roles");
    for (const role of ROLES.filter((r) => r !== "platform_administrator").concat([null])) {
      expect(entries({ platform_role: role })).not.toContain("Platform Roles");
    }
  });
});

describe("Super Admin nav: Certification modes (R2-14)", () => {
  it("is visible only to platform_administrator, in the Platform group", () => {
    expect(entries({ platform_role: "platform_administrator" })).toContain("Certification modes");
    const platform = SUPER_ADMIN_NAV_SECTIONS.find((s) => s.label === "Platform");
    expect(platform.items.map((i) => i.href)).toContain("/super-admin/certification-modes");
    for (const role of ROLES.filter((r) => r !== "platform_administrator").concat([null])) {
      expect(entries({ platform_role: role })).not.toContain("Certification modes");
    }
  });
});

describe("Tenant Stripe screens (R2-5) stay in the Org Admin area", () => {
  it("are Org Admin footer entries and appear in no Super Admin section", async () => {
    const { FOOTER_NAV_ITEMS } = await import("./BillingShell");
    const hrefs = FOOTER_NAV_ITEMS.flatMap((i) => (i.children ? i.children : [i])).map((i) => i.href);
    expect(hrefs).toContain("/organization-admin/stripe-onboarding");
    expect(hrefs).toContain("/organization-admin/payout-reconciliation");
    const superLabels = SUPER_ADMIN_NAV_SECTIONS.flatMap((s) => s.items.map((i) => i.label));
    expect(superLabels).not.toContain("Stripe");
    expect(superLabels).not.toContain("Payout Reconciliation");
  });
});
