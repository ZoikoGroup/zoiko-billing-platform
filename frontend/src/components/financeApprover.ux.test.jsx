// Finance Approver: what the screens show (items 119-130). Who may do what is the server's; this only checks what is shown.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const m = vi.hoisted(() => ({ role: "finance_approver" }));
vi.mock("../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => ({ id: 1, role: m.role }) }));

import { FINANCE_APPROVER_NAV } from "./financeApproverNav";
import { ActionCenter, QuickActions } from "./billing-shared";
import EditorOnly, { mayEditBilling } from "./EditorOnly";
import { financeApproverMayOpen } from "../config/roles";

const as = (role) => { m.role = role; };
const Icon = () => null;
beforeEach(() => as("finance_approver"));
afterEach(cleanup);

describe("the approver's sidebar (item 295)", () => {
  const links = FINANCE_APPROVER_NAV.flatMap((g) => g.children.map((c) => c.href));
  it("is their own list, in the order they work, each page once and each one they may open", () => {
    expect(FINANCE_APPROVER_NAV.map((g) => g.label)).toEqual([null, "Look up", "Money controls", "Tax", "Reports & exports"]);
    expect(FINANCE_APPROVER_NAV[0].children.map((c) => c.label)).toEqual(["My work", "Approvals"]);
    for (const href of links) expect(financeApproverMayOpen(href), href).toBe(true);
    expect(new Set(links).size).toBe(links.length);
  });
  it("has nothing that creates, sets up or belongs to somebody else", () => {
    for (const href of links) expect(href).not.toMatch(/create|settings|stripe|dunning|subscriptions|products|collections/);
  });
});

describe("buttons that change something (item 120)", () => {
  it.each([["finance_approver", false], ["auditor", false], ["billing_admin", true], ["org_admin", true]])("%s: %s", (role, shown) => {
    as(role);
    render(<EditorOnly><button>Create Invoice</button></EditorOnly>);
    expect(Boolean(screen.queryByRole("button"))).toBe(shown);
    expect(mayEditBilling()).toBe(shown);
  });
});

describe("shortcuts (item 121)", () => {
  const ACTIONS = [
    { label: "Record Payment", href: "/billing/payments", icon: Icon, writes: true }, { label: "Settings", href: "/billing/invoices/settings", icon: Icon },
    { label: "Collections", href: "/billing/collections/dashboard", icon: Icon }, { label: "Refunds", href: "/billing/refunds", icon: Icon },
  ];
  const shown = () => { render(<MemoryRouter><QuickActions actions={ACTIONS} /></MemoryRouter>); return screen.getAllByRole("button").map((b) => b.textContent); };
  it("leave out what the approver may not open or do", () => expect(shown()).toEqual(["Refunds"]));
  it("stay as they were for a billing admin", () => { as("billing_admin"); expect(shown()).toHaveLength(4); });
  it("an alert stays, without a button to a refused page", () => {
    render(<MemoryRouter><ActionCenter items={[{ title: "No tax rates", href: "/billing/tax/configuration" }, { title: "Refunds waiting", href: "/billing/refunds?status=pending_approval" }]} /></MemoryRouter>);
    expect(screen.getByText("No tax rates")).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
});

describe("an unfinished online payment setup", () => {
  it("is not something the approver is asked to fix", async () => {
    const { stripeConnectApi } = await import("../service/billingService");
    vi.spyOn(stripeConnectApi, "getPaymentReadiness").mockResolvedValue({ available: false, reason: "not_connected" });
    const { default: Banner } = await import("../modules/billing/payments/OnlinePaymentBanner");
    render(<MemoryRouter><Banner /></MemoryRouter>);
    expect(await screen.findByRole("status")).toHaveTextContent("Online payment unavailable");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("the billing admin's start page (item 129)", () => {
  it("sends an approver to My work", async () => {
    vi.doMock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: "finance_approver" }, role: "finance_approver" }) }));
    vi.resetModules();
    const { default: Page } = await import("../modules/billing-admin/WorkspaceDashboardPage");
    render(<MemoryRouter initialEntries={["/x"]}><Routes><Route path="/x" element={<Page />} /><Route path="/billing/my-work" element={<p>my work</p>} /></Routes></MemoryRouter>);
    expect(await screen.findByText("my work")).toBeInTheDocument();
  });
});

describe("the help page (item 127)", () => {
  const open = async () => {
    const { default: Help } = await import("../modules/billing-admin/WorkspaceHelpPage");
    render(<MemoryRouter><Help /></MemoryRouter>);
  };
  it("is about approving, with no link to settings", async () => {
    await open();
    expect(screen.getByText("How do I approve or reject a request?")).toBeInTheDocument();
    expect(screen.queryByText("Billing Settings")).toBeNull();
  });
  it("stays as it was for a billing admin", async () => { as("billing_admin"); await open(); expect(screen.getByText("Billing Settings")).toBeInTheDocument(); });
});
