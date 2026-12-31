import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

/* Guard: on every page of the app, for every role that has a sidebar, exactly ONE sidebar item is current and it is the
 * expected one. A page added to the route table without a row here (or without a `match` on its item) fails. */

vi.setConfig({ testTimeout: 60000 });
const auth = { user: { id: 1, email: "a@x.test", platform_role: undefined } };
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: auth.user, logout: vi.fn() }) }));
vi.mock("../hooks/useCapabilities", () => ({ default: () => ({ can: () => true, usesLegacyTax: true, ready: true }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false, loading: false, error: null }) }));
vi.mock("./useSubscriptionLock", () => ({ default: () => ({ checking: false, locked: false }), SUBSCRIPTION_PAGE: "/billing/subscription" }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {},
}));
vi.mock("../service/api", () => ({ default: { get: () => Promise.resolve({}), post: () => Promise.resolve({}) } }));

import {
  FOOTER_NAV_ITEMS, NAV_SECTIONS, SUPER_ADMIN_NAV_SECTIONS, SidebarContent, SuperAdminSidebarContent, pickCurrent,
} from "./BillingShell";
import { financeApproverMayOpen } from "../config/roles";
import {
  BILLING_ROUTES_FOR_TEST, ORG_ADMIN_ROUTE_PATHS_FOR_TEST, SUPER_ADMIN_ROUTES_FOR_TEST, WORKSPACE_ROUTE_PATHS_FOR_TEST,
} from "../App";

afterEach(() => cleanup());

const filled = (path) => path.replace(/:[A-Za-z]+/g, "7");
const B = "/billing";
const ORG_STRIPE = "/organization-admin/stripe-onboarding";

// route (as in the route table) -> the sidebar link that must be current. An array lists the accepted links when a role
// does not have the first one (e.g. the Stripe callback is "Stripe" for a Billing Admin and the Payment List for others).
const BILLING_EXPECTED = {
  [`${B}/my-actions`]: `${B}/my-actions`, [`${B}/my-work`]: `${B}/my-work`,       // the Finance Approver's home
  [B]: B, [`${B}/reports`]: `${B}/reports`, [`${B}/reports/forecast`]: `${B}/reports/forecast`, [`${B}/settings`]: `${B}/settings`,
  [`${B}/customers`]: `${B}/customers`, [`${B}/customers/dashboard`]: `${B}/customers/dashboard`, [`${B}/customers/:id`]: `${B}/customers`,
  [`${B}/customers/billing-history`]: `${B}/customers/billing-history`, [`${B}/customers/reports`]: `${B}/customers/reports`,
  [`${B}/customers/profitability`]: `${B}/customers/profitability`, [`${B}/customers/settings`]: `${B}/customers/settings`,
  [`${B}/products`]: `${B}/products`, [`${B}/products/:id`]: `${B}/products`, [`${B}/products/dashboard`]: `${B}/products/dashboard`,
  [`${B}/products/categories`]: `${B}/products/categories`, [`${B}/products/pricing-plans`]: `${B}/products/pricing-plans`,
  [`${B}/products/reports`]: `${B}/products/reports`, [`${B}/products/settings`]: `${B}/products/settings`,
  [`${B}/usage-billing`]: `${B}/usage-billing`,
  [`${B}/pricing`]: `${B}/pricing`, [`${B}/pricing/dashboard`]: `${B}/pricing/dashboard`, [`${B}/pricing/how-it-works`]: `${B}/pricing`,
  [`${B}/pricing/tier-management`]: `${B}/pricing/tier-management`, [`${B}/pricing/reports`]: `${B}/pricing/reports`,
  [`${B}/pricing/settings`]: `${B}/pricing/settings`, [`${B}/pricing/price-lists`]: `${B}/pricing/price-lists`,
  [`${B}/pricing/pricing-rules`]: `${B}/pricing/pricing-rules`, [`${B}/pricing/discounts`]: `${B}/pricing/discounts`,
  [`${B}/pricing/currency-pricing`]: `${B}/pricing/currency-pricing`, [`${B}/pricing/tax-pricing`]: `${B}/pricing/tax-pricing`,
  [`${B}/quotations`]: `${B}/quotations`, [`${B}/quotations/dashboard`]: `${B}/quotations/dashboard`, [`${B}/quotations/create`]: `${B}/quotations`,
  [`${B}/quotations/:id`]: `${B}/quotations`, [`${B}/quotations/reports`]: `${B}/quotations/reports`, [`${B}/quotations/settings`]: `${B}/quotations/settings`,
  [`${B}/contracts`]: `${B}/contracts`, [`${B}/contracts/dashboard`]: `${B}/contracts/dashboard`, [`${B}/contracts/create`]: `${B}/contracts`,
  [`${B}/contracts/:id`]: `${B}/contracts`, [`${B}/contracts/:id/edit`]: `${B}/contracts`, [`${B}/contracts/reports`]: `${B}/contracts/reports`,
  [`${B}/contracts/settings`]: `${B}/contracts/settings`, [`${B}/retainers`]: `${B}/retainers`,
  [`${B}/subscriptions`]: `${B}/subscriptions`, [`${B}/subscriptions/dashboard`]: `${B}/subscriptions/dashboard`,
  [`${B}/subscriptions/plans`]: `${B}/subscriptions/plans`, [`${B}/subscriptions/create`]: `${B}/subscriptions/create`,
  [`${B}/subscriptions/:id`]: `${B}/subscriptions`, [`${B}/subscriptions/reports`]: `${B}/subscriptions/reports`,
  [`${B}/subscriptions/settings`]: `${B}/subscriptions/settings`,
  [`${B}/invoices`]: `${B}/invoices`, [`${B}/invoices/dashboard`]: `${B}/invoices/dashboard`, [`${B}/invoices/create`]: `${B}/invoices/create`,
  [`${B}/invoices/:id`]: `${B}/invoices`, [`${B}/invoices/settings`]: `${B}/invoices/settings`, [`${B}/invoice-schedules`]: `${B}/invoice-schedules`,
  [`${B}/invoicing/reports`]: `${B}/invoicing/reports`,
  [`${B}/tax`]: `${B}/tax`, [`${B}/tax/dashboard`]: `${B}/tax/dashboard`, [`${B}/tax/configuration`]: `${B}/tax/configuration`,
  [`${B}/tax/reports`]: `${B}/tax/reports`, [`${B}/tax/settings`]: `${B}/tax/settings`, [`${B}/tax/exceptions`]: `${B}/tax/exceptions`,
  [`${B}/tax/governance`]: [`${B}/tax/governance/entities`, `${B}/tax/dashboard`], [`${B}/tax/governance/:section`]: [`${B}/tax/governance/entities`, `${B}/tax/dashboard`],
  [`${B}/approvals`]: `${B}/approvals`, [`${B}/finance/period-close`]: `${B}/finance/period-close`,
  [`${B}/finance/approval-limits`]: [`${B}/finance/approval-limits`, `${B}/finance/period-close`],
  [`${B}/collections-receivables`]: [`${B}/collections/dashboard`, `${B}/collections-receivables`], [`${B}/collections/dashboard`]: `${B}/collections/dashboard`,
  [`${B}/collections/:id`]: [`${B}/collections/dashboard`, `${B}/collections-receivables`], [`${B}/promise-to-pay`]: `${B}/promise-to-pay`,
  [`${B}/credit-notes`]: `${B}/credit-notes`, [`${B}/credit-notes/dashboard`]: `${B}/credit-notes/dashboard`, [`${B}/credit-notes/:id`]: `${B}/credit-notes`,
  [`${B}/debit-notes`]: `${B}/debit-notes`, [`${B}/debit-notes/:id`]: `${B}/debit-notes`,
  [`${B}/dunning`]: `${B}/dunning`, [`${B}/dunning/levels`]: `${B}/dunning/levels`, [`${B}/dunning/:id`]: `${B}/dunning`,
  [`${B}/payments`]: `${B}/payments`, [`${B}/payments/dashboard`]: `${B}/payments/dashboard`, [`${B}/payments/:id`]: `${B}/payments`,
  [`${B}/payments/reports`]: `${B}/payments/reports`, [`${B}/payments/settings`]: `${B}/payments/settings`,
  [`${B}/payments/stripe-connect/callback`]: [`${B}/payments/stripe`, ORG_STRIPE, `${B}/payments`], [`${B}/payments/stripe`]: [`${B}/payments/stripe`, `${B}/payments`],
  [`${B}/credits`]: `${B}/credits`,
  [`${B}/refunds`]: [`${B}/refunds/dashboard`, `${B}/refunds`], [`${B}/refunds/dashboard`]: `${B}/refunds/dashboard`, [`${B}/refunds/:id`]: [`${B}/refunds/dashboard`, `${B}/refunds`],
  [`${B}/disputes`]: `${B}/disputes`, [`${B}/disputes/:id`]: `${B}/disputes`,
  [`${B}/write-offs`]: [`${B}/write-offs/dashboard`, `${B}/write-offs`], [`${B}/write-offs/dashboard`]: `${B}/write-offs/dashboard`, [`${B}/write-offs/:id`]: [`${B}/write-offs/dashboard`, `${B}/write-offs`],
};
const ORG_ADMIN_EXPECTED = {
  "/organization-admin/dashboard": "/organization-admin/dashboard", "/organization-admin/organization": "/organization-admin/organization",
  "/organization-admin/users": "/organization-admin/users", "/organization-admin/privileged-access-log": "/organization-admin/privileged-access-log",
  "/organization-admin/accounting-export": "/organization-admin/accounting-export", "/organization-admin/stripe-onboarding": ORG_STRIPE,
  "/organization-admin/payout-reconciliation": "/organization-admin/payout-reconciliation",
  "/organization-admin/notifications": "/organization-admin/dashboard",      // no item of its own: the nearest one
};
const SA = "/super-admin";
const HUB = `${SA}/command-center`;
const SUPER_ADMIN_EXPECTED = {
  "/super-admin/my-actions": "/super-admin/my-actions",
  [`${SA}/command-center`]: HUB, [`${SA}/dashboard`]: `${SA}/dashboard`,
  [`${SA}/organizations`]: `${SA}/organizations`, [`${SA}/organizations/:organizationId`]: `${SA}/organizations`,
  [`${SA}/plan-management`]: `${SA}/plan-management`, [`${SA}/users`]: `${SA}/users`, [`${SA}/platform/lifecycle`]: `${SA}/organizations`,
  [`${SA}/support-access`]: `${SA}/support-access`, [`${SA}/tenant-health`]: HUB, [`${SA}/tenant-health/jobs`]: HUB, [`${SA}/notifications`]: HUB,
  [`${SA}/commercial/plans`]: `${SA}/commercial/plans`, [`${SA}/commercial/plans/:planId/versions`]: `${SA}/commercial/plans`,
  [`${SA}/commercial/subscriptions`]: `${SA}/commercial/plans`, [`${SA}/commercial/entitlements`]: `${SA}/commercial/plans`,
  [`${SA}/commercial/plan-entitlements`]: `${SA}/commercial/plans`, [`${SA}/commercial/overrides`]: `${SA}/commercial/plans`,
  [`${SA}/commercial/usage-diagnostics`]: `${SA}/commercial/plans`, [`${SA}/commercial/plan-changes`]: `${SA}/commercial/plans`,
  [`${SA}/commercial/evaluation-programs`]: `${SA}/commercial/plans`, [`${SA}/commercial/invoices`]: `${SA}/financial-operations`,
  [`${SA}/financial-operations`]: `${SA}/financial-operations`, [`${SA}/audit-logs`]: `${SA}/audit-logs`,
  [`${SA}/governance`]: HUB, [`${SA}/governance/privileged-sessions`]: HUB, [`${SA}/governance/data`]: HUB, [`${SA}/governance/configuration`]: HUB,
  [`${SA}/reliability`]: `${SA}/reliability`, [`${SA}/reliability/incidents`]: `${SA}/reliability`, [`${SA}/reliability/reprocessing`]: `${SA}/reliability`,
  [`${SA}/production-readiness`]: `${SA}/reliability`, [`${SA}/launch-readiness`]: HUB,
  [`${SA}/webhook-inbox`]: `${SA}/webhook-inbox`, [`${SA}/ops-health`]: `${SA}/ops-health`, [`${SA}/role-alignment`]: `${SA}/rollout-controls`,
  [`${SA}/rollout-controls`]: `${SA}/rollout-controls`, [`${SA}/platform-roles`]: `${SA}/platform-roles`, [`${SA}/zoiko-staff`]: `${SA}/zoiko-staff`,
  [`${SA}/certification-modes`]: `${SA}/certification-modes`, [`${SA}/email-delivery`]: `${SA}/email-delivery`, [`${SA}/email-templates`]: `${SA}/email-templates`,
  [`${SA}/kill-switch`]: `${SA}/kill-switch`, [`${SA}/triage`]: `${SA}/triage`,
  [`${SA}/tax-approvals`]: `${SA}/tax-approvals`, [`${SA}/tax-compliance`]: `${SA}/tax-compliance`, [`${SA}/tax-certification`]: `${SA}/tax-certification`,
  [`${SA}/market-capabilities`]: `${SA}/market-capabilities`, [`${SA}/would-have-blocked`]: `${SA}/would-have-blocked`,
  [`${SA}/release-evidence`]: `${SA}/release-evidence`, [`${SA}/pilot-readiness`]: `${SA}/pilot-readiness`,
  [`${SA}/tax`]: `${SA}/tax/inbox`, [`${SA}/tax/:section`]: `${SA}/tax/inbox`,
};
const WORKSPACE_EXPECTED = Object.fromEntries(WORKSPACE_ROUTE_PATHS_FOR_TEST.map((p) => [p, p]));
const accepted = (v) => (Array.isArray(v) ? v : [v]);

// The highlighted item and the item a screen reader is told is current are the same one, on every route (aria-current="page").
const currentHrefs = (container) => {
  const hrefs = (sel) => [...container.querySelectorAll(sel)].map((el) => el.getAttribute("href"));
  const highlighted = hrefs('[data-nav-current="true"]');
  expect(hrefs('[aria-current="page"]'), "aria-current marks exactly the highlighted item").toEqual(highlighted);
  return highlighted;
};
const side = (role, path) => {
  const { container } = render(<MemoryRouter initialEntries={[path]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);
  const found = currentHrefs(container);
  cleanup();
  return found;
};

describe("the route tables and this guard agree", () => {
  it("every /billing route has a row in BILLING_EXPECTED, and no row is stale", () => {
    const routes = BILLING_ROUTES_FOR_TEST.map((r) => r.path).filter((p) => !p.startsWith("/billing/workspace"));
    expect(routes.filter((p) => !(p in BILLING_EXPECTED))).toEqual([]);
    expect(Object.keys(BILLING_EXPECTED).filter((p) => !routes.includes(p))).toEqual([]);
  });
  it("every super admin route has a row, and no row is stale", () => {
    const routes = SUPER_ADMIN_ROUTES_FOR_TEST.map((r) => r.path);
    expect(routes.filter((p) => !(p in SUPER_ADMIN_EXPECTED))).toEqual([]);
    expect(Object.keys(SUPER_ADMIN_EXPECTED).filter((p) => !routes.includes(p))).toEqual([]);
  });
  it("every organization admin page has a row", () => {
    expect(ORG_ADMIN_ROUTE_PATHS_FOR_TEST.filter((p) => !(p in ORG_ADMIN_EXPECTED))).toEqual([]);
  });
});

describe("no link appears twice in a sidebar", () => {
  it("hrefs and labels are unique inside each billing section, and 'Pricing Plans' names two different pages", () => {
    for (const section of NAV_SECTIONS) {
      const hrefs = (section.children || []).map((c) => c.href);
      expect(new Set(hrefs).size, section.label).toBe(hrefs.length);
    }
    const labels = NAV_SECTIONS.flatMap((s) => (s.children || []).map((c) => c.label)).filter((l) => /Pricing Plans/.test(l));
    expect(new Set(labels).size).toBe(labels.length);
    const footer = FOOTER_NAV_ITEMS.flatMap((i) => i.children || [i]).map((i) => i.href);
    expect(new Set(footer).size).toBe(footer.length);
    const sa = SUPER_ADMIN_NAV_SECTIONS.flatMap((s) => s.items).map((i) => i.href);
    expect(new Set(sa).size).toBe(sa.length);
  });
  it("Org Admin sees 'Zoiko Subscription' once", () => {
    const { container } = render(<MemoryRouter initialEntries={["/organization-admin/dashboard"]}><SidebarContent role="org_admin" onNavigate={() => {}} /></MemoryRouter>);
    expect([...container.querySelectorAll("a")].filter((a) => /Zoiko Subscription/.test(a.textContent))).toHaveLength(1);
  });
});

describe("pickCurrent", () => {
  it("the most specific item wins; an exact item loses to a longer prefix and wins a tie", () => {
    const items = [
      { href: "/billing/tax", exact: true }, { href: "/billing/tax/dashboard", match: ["/billing/tax"] },
      { href: "/billing/tax/governance/overview", match: ["/billing/tax/governance"] },
    ];
    expect(pickCurrent(items, "/billing/tax").item.href).toBe("/billing/tax");
    expect(pickCurrent(items, "/billing/tax/governance/x").item.href).toBe("/billing/tax/governance/overview");
    expect(pickCurrent(items, "/billing/tax/exceptions").item.href).toBe("/billing/tax/dashboard");
  });
});

describe("billing sidebar: exactly one correct item is current", () => {
  const ROLES_STRICT = ["org_admin", "billing_admin"];
  const ROLES_LOOSE = ["finance_approver", "auditor"];
  const check = (path, expected, roles, strict) => {
    for (const role of roles) {
      // The Finance Approver is redirected away from pages outside its allow-list, so no sidebar state is needed there.
      if (role === "finance_approver" && !financeApproverMayOpen(filled(path))) continue;
      if (path.endsWith("/my-work") && role !== "finance_approver") continue;      // everybody else is sent to My actions
      const found = side(role, filled(path));
      const label = `${role} on ${path}`;
      if (strict) expect(found, label).toHaveLength(1);
      else expect(found.length, label).toBeLessThanOrEqual(1);
      for (const href of found) expect(accepted(expected), label).toContain(href);
    }
  };
  it("every /billing page", () => {
    for (const [path, expected] of Object.entries(BILLING_EXPECTED)) {
      check(path, expected, ROLES_STRICT, true);
      check(path, expected, ROLES_LOOSE, false);
    }
  });
  it("organization admin pages (Org Admin: exactly one; Finance Approver: at most one)", () => {
    for (const path of ORG_ADMIN_ROUTE_PATHS_FOR_TEST) {
      check(path, ORG_ADMIN_EXPECTED[path], ["org_admin"], true);
      check(path, ORG_ADMIN_EXPECTED[path], ["finance_approver"], false);
    }
  });
  it("workspace pages (Billing Admin)", () => {
    for (const path of WORKSPACE_ROUTE_PATHS_FOR_TEST) check(path, WORKSPACE_EXPECTED[path], ["billing_admin"], true);
  });
});

describe("super admin sidebar: exactly one correct item is current for every role that sees it", () => {
  const ROLES = [undefined, "platform_administrator", "security_operator", "reliability_operator", "support_operator", "billing_operator",
    "tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "auditor"];
  const visibleFor = (user) => {
    const sections = SUPER_ADMIN_NAV_SECTIONS.filter((s) => !s.visibleTo || s.visibleTo(user));
    return new Set(sections.flatMap((s) => s.items.filter((i) => !i.visibleTo || i.visibleTo(user)).map((i) => i.href)));
  };
  it("every super admin page", () => {
    for (const platformRole of ROLES) {
      auth.user = { id: 1, email: "a@x.test", platform_role: platformRole };
      const visible = visibleFor(auth.user);
      for (const [path, expected] of Object.entries(SUPER_ADMIN_EXPECTED)) {
        const { container } = render(<MemoryRouter initialEntries={[filled(path)]}>
          <SuperAdminSidebarContent onNavigate={() => {}} cockpit={{ openIncidents: 0, killSwitchEnabled: false }} collapsed={false} onToggleCollapsed={() => {}} />
        </MemoryRouter>);
        const found = currentHrefs(container);
        cleanup();
        const label = `${platformRole || "super_admin"} on ${path}`;
        const fixed = [`${SA}/dashboard`, `${SA}/triage`, `${SA}/kill-switch`];
        if (visible.has(expected) || fixed.includes(expected)) expect(found, label).toEqual([expected]);
        else expect(found, label).toEqual([]);          // a page this role has no item for lights nothing
      }
    }
  });
});

describe("Tax sidebar section (23 Dec 2026)", () => {
  const tax = NAV_SECTIONS.find((s) => s.label === "Tax");

  it("has the agreed items in order, with labels short enough not to be cut off", () => {
    expect(tax.children.map((c) => c.label)).toEqual([
      "Tax overview", "Manual tax rates", "Manual tax settings", "Governed tax", "Exceptions", "Reports", "Settings"]);
    tax.children.forEach((c) => expect(c.label.length, c.label).toBeLessThanOrEqual(22));
    expect(tax.children.some((c) => /legacy/i.test(c.label))).toBe(false);
  });

  it("keeps every old address: the same links as before the rename", () => {
    expect(tax.children.map((c) => c.href)).toEqual([
      "/billing/tax/dashboard", "/billing/tax", "/billing/tax/configuration", "/billing/tax/governance/entities",
      "/billing/tax/exceptions", "/billing/tax/reports", "/billing/tax/settings"]);
  });

  it("only the manual items depend on the legacy regime", () => {
    expect(tax.children.filter((c) => c.legacyTaxOnly).map((c) => c.label)).toEqual(["Manual tax rates", "Manual tax settings"]);
  });

  it("exactly one item is current on every tax route, including the governed tabs", () => {
    const routes = ["/billing/tax", "/billing/tax/dashboard", "/billing/tax/configuration", "/billing/tax/exceptions", "/billing/tax/reports",
      "/billing/tax/settings", "/billing/tax/governance/overview", "/billing/tax/governance/reports", "/billing/tax/governance/activations",
      "/billing/tax/governance/regime", "/billing/tax/unknown-future-page"];
    const expected = ["Manual tax rates", "Tax overview", "Manual tax settings", "Exceptions", "Reports", "Settings", "Tax overview", "Governed tax",
      "Governed tax", "Governed tax", "Tax overview"];
    routes.forEach((r, i) => expect(pickCurrent(tax.children, r).item.label, r).toBe(expected[i]));
  });
});

describe("Tax sidebar: every item highlights on its own page (aria-current)", () => {
  const labelOfCurrent = (path) => {
    const { container } = render(<MemoryRouter initialEntries={[path]}><SidebarContent role="org_admin" onNavigate={() => {}} /></MemoryRouter>);
    const links = [...container.querySelectorAll('a[aria-current="page"]')];
    const found = links.map((a) => a.textContent.trim());
    cleanup();
    return found;
  };
  it.each([
    ["/billing/tax/dashboard", "Tax overview"],
    ["/billing/tax/governance/overview", "Tax overview"],      // the governed Overview page is titled Tax overview
    ["/billing/tax", "Manual tax rates"],
    ["/billing/tax/configuration", "Manual tax settings"],
    ["/billing/tax/governance/entities", "Governed tax"],
    ["/billing/tax/governance/registrations", "Governed tax"],
    ["/billing/tax/governance/reports", "Governed tax"],
    ["/billing/tax/exceptions", "Exceptions"],
    ["/billing/tax/reports", "Reports"],
    ["/billing/tax/settings", "Settings"],
  ])("%s highlights only %s", (path, label) => {
    expect(labelOfCurrent(path)).toEqual([label]);
  });
});

// Item 201 (29 Dec 2026): the Super Admin menu scrolls on its own, with headings that can be read and found by a screen reader.
describe("the Super Admin sidebar", () => {
  it("scrolls by itself, has section headings, and brings the current page into view", () => {
    auth.user = { id: 1, email: "a@x.test", platform_role: undefined };
    const seen = [];
    const before = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (options) { seen.push([this.getAttribute("href"), options.block]); };
    try {
      render(<MemoryRouter initialEntries={["/super-admin/email-templates"]}><SuperAdminSidebarContent onNavigate={() => {}} cockpit={{ openIncidents: 0, killSwitchEnabled: false }} collapsed={false} onToggleCollapsed={() => {}} /></MemoryRouter>);
    } finally { Element.prototype.scrollIntoView = before; }
    const nav = screen.getByRole("navigation", { name: "Super Admin navigation" });
    expect(nav.className).toMatch(/overflow-y-auto/);
    expect(nav.className).toMatch(/min-h-0/);
    const headings = [...nav.querySelectorAll("h2")];
    expect(headings.length).toBeGreaterThan(3);
    headings.forEach((h) => expect(h.className).toContain("text-slate-300"));
    expect(seen).toEqual([["/super-admin/email-templates", "nearest"]]);
    cleanup();
  });
});
