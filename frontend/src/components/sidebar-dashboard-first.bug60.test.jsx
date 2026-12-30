import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

/* BUG-60: every sidebar category opens with its dashboard; a dashboard that belongs to one list comes just before it. */

vi.setConfig({ testTimeout: 30000 });
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, email: "a@x.test" }, logout: vi.fn() }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false, loading: false, error: null }) }));
vi.mock("../hooks/useApprovalCounts", () => ({ default: () => ({ total: null, reload: () => {} }) }));
vi.mock("./useSubscriptionLock", () => ({ default: () => ({ checking: false, locked: false }), SUBSCRIPTION_PAGE: "/billing/subscription" }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {},
}));

import { NAV_SECTIONS, SidebarContent } from "./BillingShell";

const order = (label) => NAV_SECTIONS.find((s) => s.label === label).children.map((c) => c.label);

describe("sidebar order (BUG-60)", () => {
  it.each(NAV_SECTIONS.map((s) => [s.label, s]))("%s starts with its dashboard", (_label, section) => {
    expect(section.children[0].label).toMatch(/(Dashboard|Tax overview)$/);
  });

  it.each([
    ["Payments", "Payment Dashboard", "Payment List"],
    ["Payments", "Collections Dashboard", "Receivables & Collections"],
    ["Payments", "Refund Dashboard", "Refunds"],
    ["Payments", "Write-off Dashboard", "Write-offs"],
    ["Invoicing", "Credit Note Dashboard", "Credit Notes"],
  ])("%s: %s comes just before %s", (section, dashboard, list) => {
    const labels = order(section);
    expect(labels.indexOf(list) - labels.indexOf(dashboard)).toBe(1);
  });

  it("shows Payment Dashboard above Payment List on screen", () => {
    render(<MemoryRouter initialEntries={["/billing/payments"]}><SidebarContent role="org_admin" onNavigate={() => {}} /></MemoryRouter>);
    const dashboard = screen.getByRole("link", { name: "Payment Dashboard" });
    const list = screen.getByRole("link", { name: "Payment List" });
    expect(dashboard.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
