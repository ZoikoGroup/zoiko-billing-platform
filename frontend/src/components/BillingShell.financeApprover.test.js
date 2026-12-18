import { describe, it, expect } from "vitest";
import { financeApproverSections, APPROVALS_NAV_ITEM, FINANCE_CONTROLS_NAV_ITEM } from "./BillingShell";

const sections = [
  { label: "Customers", children: [{ label: "All", href: "/billing/customers" }, { label: "Settings", href: "/billing/customers/settings" }] },
  { label: "Invoices", children: [{ label: "List", href: "/billing/invoices" }, { label: "New", href: "/billing/invoices/create" }] },
  { label: "Products", children: [{ label: "Catalogue", href: "/billing/products" }] },
  { label: "Tax", children: [{ label: "Governance", href: "/billing/tax/governance" }, { label: "Configuration", href: "/billing/tax/configuration" }] },
];

describe("Finance Approver navigation", () => {
  const result = financeApproverSections(sections);
  const links = result.flatMap((s) => s.children.map((c) => c.href));
  it("keeps read-only money and tax screens", () => {
    expect(links).toEqual(expect.arrayContaining(["/billing/customers", "/billing/invoices", "/billing/tax/governance"]));
  });
  it("drops anything that creates or edits", () => {
    expect(links).not.toContain("/billing/invoices/create");
    expect(links).not.toContain("/billing/customers/settings");
    expect(links).not.toContain("/billing/tax/configuration");
    expect(links).not.toContain("/billing/products");
  });
  it("shows Subscriptions read-only: the list, no plans, create, reports or settings; payment settings stay out", () => {
    const subs = financeApproverSections([
      { label: "Subscriptions", children: [
        { label: "Dashboard", href: "/billing/subscriptions/dashboard" }, { label: "Subscription List", href: "/billing/subscriptions" },
        { label: "Plans", href: "/billing/subscriptions/plans" }, { label: "Create Subscription", href: "/billing/subscriptions/create" },
        { label: "Reports", href: "/billing/subscriptions/reports" }, { label: "Settings", href: "/billing/subscriptions/settings" } ] },
      { label: "Payments", children: [{ label: "Settings", href: "/billing/payments/settings" }] },
    ]);
    expect(subs.flatMap((s) => s.children.map((c) => c.href))).toEqual(["/billing/subscriptions"]);
  });
  it("drops sections left empty", () => {
    expect(result.map((s) => s.label)).not.toContain("Products");
  });
  it("defines the inbox and finance-controls entries", () => {
    expect(APPROVALS_NAV_ITEM.badge).toBe(true);
    expect(FINANCE_CONTROLS_NAV_ITEM.href).toBe("/billing/finance/period-close");
  });
});
