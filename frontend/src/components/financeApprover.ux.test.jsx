// Finance Approver: what the screens show (items 119-130). Who may do what is the server's; this only checks what is shown.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const m = vi.hoisted(() => ({ role: "finance_approver" }));
vi.mock("../api/client", async (orig) => ({ ...(await orig()), getStoredUser: () => ({ id: 1, role: m.role }) }));

import { FINANCE_CONTROLS_NAV_ITEM, FINANCE_FOOTER_NAV_ITEMS, NAV_SECTIONS, financeApproverSections } from "./BillingShell";
import { ActionCenter, QuickActions } from "./billing-shared";
import EditorOnly, { mayEditBilling } from "./EditorOnly";
import { financeApproverMayOpen, mayFollowLink } from "../config/roles";
import { setupSteps } from "../modules/tax-governance/SetupStepper";

const as = (role) => { m.role = role; };
const Icon = () => null;
beforeEach(() => as("finance_approver"));
afterEach(cleanup);

describe("the approver's sidebar", () => {
  it("shows only pages they may open, each once", () => {
    const items = financeApproverSections(NAV_SECTIONS).flatMap((s) => s.children || [s]);
    const hrefs = [FINANCE_CONTROLS_NAV_ITEM.href, ...items.map((i) => i.href)];
    expect(hrefs.length).toBeGreaterThan(15);
    for (const href of hrefs) expect(financeApproverMayOpen(href), href).toBe(true);
    expect(new Set(hrefs).size).toBe(hrefs.length);
    for (const c of FINANCE_FOOTER_NAV_ITEMS.flatMap((s) => s.children)) expect(mayFollowLink("finance_approver", c.href), c.href).toBe(true);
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

describe("the tax setup steps (item 125)", () => {
  const step = (acts) => setupSteps({ id: 1, tax_regime: "LEGACY_MANUAL" }, { incomplete: false, progress: { registrations: [], activations: [], changes: [] }, acts });
  it("name the Org Admin and give the approver no setup button", () => {
    expect(step(false)[1].who).toBe("Your Org Admin");
    expect(step(false).some((s) => s.action)).toBe(false);
    expect(step(false).some((s) => /You/.test(`${s.actor}`) || /^You /.test(s.who))).toBe(false);
  });
  it("stay as they were for the Org Admin", () => { expect(step(true)[1]).toMatchObject({ who: "You (Org Admin)", action: "Add registration" }); });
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
  it("sends an approver to Approvals", async () => {
    vi.doMock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: "finance_approver" }, role: "finance_approver" }) }));
    vi.resetModules();
    const { default: Page } = await import("../modules/billing-admin/WorkspaceDashboardPage");
    render(<MemoryRouter initialEntries={["/x"]}><Routes><Route path="/x" element={<Page />} /><Route path="/billing/approvals" element={<p>inbox</p>} /></Routes></MemoryRouter>);
    expect(await screen.findByText("inbox")).toBeInTheDocument();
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
