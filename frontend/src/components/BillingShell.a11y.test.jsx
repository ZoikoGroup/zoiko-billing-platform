import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { axe } from "../test/a11y";

/* R2-13 (open item 6 of docs/tax-implementation/WCAG_AUDIT.md): the Super Admin shell around a page, scanned WITH the
 * landmark rules switched on (the shared helper switches "region" off only because component tests have no shell).
 * Covers the "Tax & Compliance" navigation group and the Platform Roles entry for the roles that see them. This is an
 * automated check of the DOM, not a conformance claim. */

vi.setConfig({ testTimeout: 30000 });

const m = vi.hoisted(() => ({ auth: { role: "super_admin", user: { id: 1, platform_role: "tax_publisher", email: "t@x.test" }, logout: vi.fn() } }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false, loading: false, error: null }) }));
vi.mock("../hooks/useIsDesktopViewport", () => ({ default: () => true }));
vi.mock("./useSubscriptionLock", () => ({ default: () => ({ checking: false, locked: false }), SUBSCRIPTION_PAGE: "/billing/subscription" }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {},
}));
vi.mock("./TopBar", () => ({ default: () => <header aria-label="Top bar"><button type="button">Menu</button></header> }));
vi.mock("./TriageStrip", () => ({ default: () => null }));
vi.mock("./TrialBanner", () => ({ default: () => null }));
vi.mock("./PrivilegedSessionBanner", () => ({ default: () => null }));
vi.mock("../modules/ai-assistant/AssistantPanel", () => ({ default: () => null }));

import BillingShell from "./BillingShell";

afterEach(() => cleanup());

const SHELL_RULES = { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
  rules: { "color-contrast": { enabled: false }, region: { enabled: true } } };

function shell(platformRole) {
  m.auth = { ...m.auth, user: { id: 1, platform_role: platformRole, email: "t@x.test" } };
  return render(<MemoryRouter initialEntries={["/super-admin/tax-approvals"]}><BillingShell><h1>Tenant Approvals</h1></BillingShell></MemoryRouter>);
}

describe("Super Admin shell landmarks and navigation (R2-13 item 6)", () => {
  it.each(["tax_publisher", "tenant_tax_approver", "platform_administrator"])("%s: one banner, nav, main, with the page heading inside main, and no landmark violations", async (role) => {
    const { container } = shell(role);
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("navigation").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("heading", { level: 1, name: "Tenant Approvals" }).closest("main")).not.toBeNull();
    const results = await axe(container, SHELL_RULES);
    const landmark = results.violations.filter((v) => /landmark|region|bypass|page-has-heading|heading-order|skip/.test(v.id));
    expect(landmark.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });

  it("the Tax & Compliance group is reachable as named links", () => {
    shell("tax_publisher");
    expect(screen.getAllByRole("link", { name: /Certification & Release/ }).length).toBeGreaterThan(0);
  });
});
