import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: m.role }, role: m.role, logout: vi.fn() }) }));
vi.mock("../service/sessionStorage", async (actual) => ({ ...(await actual()), getStoredUser: () => ({ id: 1, organization_id: 1, role: m.role }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({}) }));
vi.mock("../service/billingConfigCache", () => ({ loadGlobalBillingConfig: () => new Promise(() => {}), subscribeBillingConfigInvalidation: () => () => {} }));

import { BILLING_ROUTES_FOR_TEST } from "../App";
import { SidebarContent } from "./BillingShell";
import PageTabs from "./PageTabs";
import { countsMoment, forgetCounts, noteAnswer, noteChange } from "../service/paymentCounts";
import { apiRequest } from "../service/api";

const BEFORE = JSON.parse(readFileSync("src/components/sidebar-before-268.json", "utf8"));
const A = "/api/billing";
const side = (path = "/billing/payments", role = "org_admin") => {
  m.role = role;
  return render(<MemoryRouter initialEntries={[path]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);
};
const payments = () => {
  const b = screen.getByRole("button", { name: "Payments" });
  if (b.getAttribute("aria-expanded") !== "true") fireEvent.click(b);
  return within(document.getElementById("nav-section-payments"));
};
const labels = () => payments().getAllByRole("link").map((a) => a.textContent.trim());
const NINE = ["Payment Dashboard", "Payment List", "Credits", "Disputes", "Dunning", "Dunning Levels", "Promise to Pay", "Reports", "Settings"];
const ALL = ["Payment Dashboard", "Payment List", "Receivables", "Credits", "Refunds", "Write-offs", "Disputes", "Dunning", "Dunning Levels", "Promise to Pay", "Reports", "Settings"];

beforeEach(() => { window.localStorage.clear(); act(() => forgetCounts()); m.role = "org_admin"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("item 372: the Payments group", () => {
  it("has the three combined entries and the nine that stay", () => {
    side();
    expect(labels()).toEqual(ALL);
    expect(ALL.filter((l) => !["Receivables", "Refunds", "Write-offs"].includes(l))).toEqual(NINE);
  });
  it("an Auditor has the same without Disputes, as before", () => {
    side("/billing/payments", "auditor");
    expect(labels()).toEqual(ALL.filter((l) => l !== "Disputes"));
  });
  it("a Billing Admin keeps Stripe here: they have no Payments & Integrations group, so it is their only entry", () => {
    side("/billing/payments", "billing_admin");
    expect(labels()).toEqual(["Payment Dashboard", "Payment List", "Stripe", ...ALL.slice(2)]);
    expect(screen.queryByRole("button", { name: "Payments & Integrations" })).toBeNull();
  });
  it("a Finance Approver's own menu has no Payments group and is unchanged", () => {
    side("/billing/my-work", "finance_approver");
    expect(screen.queryByRole("button", { name: "Payments" })).toBeNull();
    for (const line of BEFORE.finance_approver.filter((l) => / \| \/billing\/(refunds|write-offs)$/.test(l))) {
      expect(screen.getByRole("link", { name: line.split(" | ")[0] })).toHaveAttribute("href", line.split(" | ")[2]);
    }
  });
  it.each([
    ["/billing/refunds", "Refunds"], ["/billing/refunds/dashboard", "Refunds"], ["/billing/refunds/7", "Refunds"],
    ["/billing/write-offs", "Write-offs"], ["/billing/write-offs/dashboard", "Write-offs"],
    ["/billing/collections-receivables", "Receivables"], ["/billing/collections/dashboard", "Receivables"], ["/billing/collections/7", "Receivables"],
    ["/billing/promise-to-pay", "Promise to Pay"],
  ])("on %s only %s is highlighted", (path, label) => {
    side(path);
    expect(payments().getAllByRole("link", { current: "page" }).map((a) => a.textContent.trim())).toEqual([label]);
  });
});

describe("item 372: the tabs", () => {
  const Where = () => { const l = useLocation(); return <output>{l.pathname + l.search}</output>; };
  const tabs = [{ key: "dashboard", label: "Dashboard", hint: "Dashboard: totals and trends", path: "/billing/refunds/dashboard", Page: () => <p>figures</p> },
    { key: "list", label: "List", hint: "List: every refund, with filters", path: "/billing/refunds", Page: () => <input aria-label="search" defaultValue="" /> }];
  const page = (path, more) => render(<MemoryRouter initialEntries={[path]}><PageTabs label="Refunds" tabs={tabs} entry="/billing/refunds" {...more} /><Where /></MemoryRouter>);

  it("the entry opens the Dashboard first, then the tab used last", () => {
    side(); expect(payments().getByRole("link", { name: "Refunds" })).toHaveAttribute("href", "/billing/refunds/dashboard");
    cleanup(); page("/billing/refunds/dashboard");
    fireEvent.click(screen.getByRole("tab", { name: "List" }));
    expect(screen.getByLabelText("search")).toBeInTheDocument();
    cleanup(); side(); expect(payments().getByRole("link", { name: "Refunds" })).toHaveAttribute("href", "/billing/refunds");
  });
  it("says what each tab is on hover", () => {
    page("/billing/refunds");
    expect(screen.getByRole("tab", { name: "List" })).toHaveAttribute("title", "List: every refund, with filters");
    expect(screen.getByRole("tab", { name: "List" })).toHaveAttribute("aria-selected", "true");
  });
  it("a role that may not open the dashboard gets the list without tabs", () => {
    m.role = "finance_approver";
    page("/billing/refunds");
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByLabelText("search")).toBeInTheDocument();
  });
  it("a ?tab= of a page that has its own entry now goes there", () => {
    page("/billing/refunds?tab=promises", { moved: { promises: "/billing/promise-to-pay" } });
    expect(screen.getByRole("status")).toHaveTextContent("/billing/promise-to-pay");
  });
});

describe("item 372: the old addresses, as the app routes them", () => {
  const open = (path) => {
    vi.stubGlobal("fetch", () => new Promise(() => {}));
    render(<MemoryRouter initialEntries={[path]}>{BILLING_ROUTES_FOR_TEST.find((r) => r.path === path).element}</MemoryRouter>);
  };
  it.each([
    ["/billing/refunds/dashboard", "Refunds", "Dashboard"], ["/billing/refunds", "Refunds", "List"],
    ["/billing/write-offs/dashboard", "Write-offs", "Dashboard"], ["/billing/write-offs", "Write-offs", "List"],
    ["/billing/collections/dashboard", "Receivables", "Dashboard"], ["/billing/collections-receivables", "Receivables", "List"],
  ])("%s opens %s on the %s tab", (path, name, tab) => {
    open(path);
    const bar = within(screen.getByRole("tablist", { name }));
    expect(bar.getAllByRole("tab").map((t) => t.textContent)).toEqual(["Dashboard", "List"]);
    expect(bar.getByRole("tab", { selected: true })).toHaveTextContent(tab);
  });
  it.each(["/billing/refunds", "/billing/write-offs", "/billing/collections-receivables"])("a Finance Approver is not offered the dashboard of %s", (path) => {
    m.role = "finance_approver";
    open(path);
    expect(screen.queryByRole("tab", { name: "Dashboard" })).toBeNull();
  });
});

describe("item 372: the counts", () => {
  const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, "0")).join("-"); };
  const load = () => act(() => {
    noteAnswer(`${A}/refunds/dashboard-stats`, { pending_approval_count: 2 });
    noteAnswer(`${A}/write-offs/dashboard-stats`, { pending_approval_count: 1 });
    noteAnswer(`${A}/collections/dashboard-stats`, { overdue_invoice_count: 6 });
    noteAnswer(`${A}/disputes?page=1&per_page=20`, { total: 2, items: [{ status: "needs_response" }, { status: "won" }] });
    noteAnswer(`${A}/promise-to-pay?page=1&per_page=10`, { total: 2, items: [{ status: "pending", promise_date: today() }, { status: "pending", promise_date: "2020-01-01" }] });
  });
  const shown = () => payments().queryAllByTestId(/^count-/).map((a) => [a.textContent, a.title, a.getAttribute("href")]);

  it("are the numbers of the pages, each with what it counts and a link to those items", () => {
    side(); load();
    expect(shown()).toEqual([
      ["6 overdue", "6 invoices past the due date", "/billing/collections-receivables?view=queue"],
      ["2 waiting", "2 refunds waiting for approval", "/billing/refunds?status=pending_approval"],
      ["1 waiting", "1 write-off waiting for approval", "/billing/write-offs?status=pending_approval"],
      ["1 open", "1 dispute still open", "/billing/disputes"],
      ["1 due", "1 promise to pay due today", "/billing/promise-to-pay"],
    ]);
  });
  it("appear without taking the keyboard focus from the entry", () => {
    side();
    const entry = payments().getByRole("link", { name: "Refunds" });
    entry.focus(); load();
    expect(document.activeElement).toBe(entry);
    expect(entry).toBeInTheDocument();
  });
  it("0 shows nothing, and so does a list that is only partly loaded", () => {
    side(); load();
    act(() => {
      noteAnswer(`${A}/refunds/dashboard-stats`, { pending_approval_count: 0 });
      noteAnswer(`${A}/disputes?page=1&per_page=20`, { total: 25, items: [{ status: "needs_response" }] });
    });
    expect(shown().map(([t]) => t)).toEqual(["6 overdue", "1 waiting", "1 due"]);
  });
  it("go away when something is saved, and an answer from before the save is not used", () => {
    side(); load();
    const before = countsMoment();
    act(() => noteChange(`${A}/refunds/4/approve`));
    expect(shown()).toEqual([]);
    act(() => noteAnswer(`${A}/refunds/dashboard-stats`, { pending_approval_count: 2 }, before));
    expect(shown()).toEqual([]);
  });
  it("come from the answers the pages load, without a request of their own", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ pending_approval_count: 3 }), { headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetch);
    side(); payments();
    const asked = () => fetch.mock.calls.filter(([u]) => /refunds|write-offs|collections|disputes|promise/.test(u)).length;
    expect(asked()).toBe(0);
    await act(() => apiRequest(`${A}/refunds/dashboard-stats`));
    await waitFor(() => expect(shown().map(([t]) => t)).toEqual(["3 waiting"]));
    expect(asked()).toBe(1);
  });
});
