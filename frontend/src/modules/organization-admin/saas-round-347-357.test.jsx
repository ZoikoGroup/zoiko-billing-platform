import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

const m = vi.hoisted(() => ({ mine: {}, ready: vi.fn(), role: "org_admin" }));
vi.mock("../../hooks/useMyActions", async (actual) => ({ ...(await actual()), default: () => m.mine }));
vi.mock("../tax-governance/smartHelpService", async (actual) => ({ ...(await actual()), getReadyToInvoice: () => m.ready() }));
vi.mock("../../api/client", async (actual) => ({ ...(await actual()), getStoredUser: () => ({ role: m.role }) }));

import CompanyMark from "../../components/CompanyMark";
import { BusinessInsights } from "../../components/billing-shared";
import PageTabs from "../../components/PageTabs";
import companyLabel from "../../utils/companyLabel";
import { comingUp, monthChange, overdueCollected } from "../billing/utils/insights";
import ReadyToInvoice from "../tax-governance/ReadyToInvoice";
import NeedsAttention from "./NeedsAttention";
import { needsInWords, stateInWords } from "./stripeWords";

const at = (node, path = "/") => render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>);
beforeEach(() => { window.localStorage.clear(); m.role = "org_admin"; });
afterEach(cleanup);

describe("347: needs your attention", () => {
  const row = (n, more = {}) => ({ key: `k${n}`, group: "do", kind: "step", title: `Thing ${n}`, detail: "why", action: "Open", link: `/x/${n}`, ...more });
  it("shows five at most, urgent ones first, with the way to all of them", () => {
    m.mine = { items: [1, 2, 3, 4, 5, 6].map((n) => row(n)).concat(row(7, { kind: "alert" }), row(8, { group: "waiting" })), ready: true, error: false, reload: vi.fn() };
    at(<NeedsAttention role="org_admin" />);
    const items = within(screen.getByTestId("needs-attention")).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    expect(items[0]).toHaveTextContent("Thing 7");
    expect(screen.getByRole("link", { name: "See all 7" })).toBeInTheDocument();
  });
  it("says so when there is nothing, and shows a skeleton while loading", () => {
    m.mine = { items: [], ready: true, error: false, reload: vi.fn() };
    at(<NeedsAttention role="org_admin" />);
    expect(screen.getByText(/All caught up/)).toBeInTheDocument();
    cleanup();
    m.mine = { items: [], ready: false, error: false, reload: vi.fn() };
    at(<NeedsAttention role="org_admin" />);
    expect(screen.getByRole("status", { name: /Loading/ })).toBeInTheDocument();
  });
});

describe("348: ready to invoice", () => {
  const rows = (done) => [{ key: "details", label: "Company details", required: true, done, detail: done ? "Saved." : "Missing: legal name.", button: "Add", link: "/x" }];
  const company = (id, more = {}) => ({ entity_id: id, name: `Company ${id}`, ready: true, invoiced: true, test: false, rows: rows(true), ...more });
  it("test companies are marked and folded away", async () => {
    m.ready.mockResolvedValue({ items: [company(1, { ready: false, rows: rows(false) }), company(2, { test: true })] });
    at(<ReadyToInvoice />);
    expect(await screen.findByText("1 thing left: legal name")).toBeInTheDocument();
    const tests = screen.getByTestId("ready-tests");
    expect(tests.open).toBe(false);
    expect(tests).toHaveTextContent("Test companies (1)");
    expect(within(tests).getByText("TEST")).toBeInTheDocument();
  });
  it("is one line when everything is ready and invoiced; hiding it is remembered, and it comes back when something is missing", async () => {
    m.ready.mockResolvedValue({ items: [company(1)] });
    at(<ReadyToInvoice />);
    expect(await screen.findByTestId("ready-line")).toHaveTextContent("Ready");
    fireEvent.click(screen.getByRole("button", { name: "Hide Ready to invoice" }));
    expect(screen.queryByTestId("ready-line")).toBeNull();
    cleanup(); at(<ReadyToInvoice />);
    expect(await screen.findByRole("button", { name: 'Show "Ready to invoice"' })).toBeInTheDocument();
    cleanup(); m.ready.mockResolvedValue({ items: [company(1, { ready: false, rows: rows(false) })] }); at(<ReadyToInvoice />);
    expect(await screen.findByTestId("ready-to-invoice")).toBeInTheDocument();
  });
});

describe("352 and 370: pages with tabs", () => {
  const Where = () => { const l = useLocation(); return <output>{l.pathname + l.search}</output>; };
  const tabs = [{ key: "list", label: "Refunds", Page: () => <p>the list</p>, path: "/billing/refunds" },
    { key: "dashboard", label: "Dashboard", Page: () => <p>the figures</p>, path: "/billing/refunds/dashboard" }];
  const page = (list = tabs) => <><PageTabs label="Refunds" tabs={list} /><Where /></>;
  it("every tab opens at its own address, and a click goes to the other one's", () => {
    at(page(), "/billing/refunds/dashboard");
    expect(screen.getByText("the figures")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("/billing/refunds/dashboard");
    fireEvent.click(screen.getByRole("tab", { name: "Refunds" }));
    expect(screen.getByText("the list")).toBeInTheDocument();
    expect(screen.getByRole("status").textContent).toBe("/billing/refunds");
  });
  it("a ?tab= link from #268 still opens the right tab, with the rest of the address kept", () => {
    at(page(), "/billing/refunds?tab=dashboard&range=30");
    expect(screen.getByText("the figures")).toBeInTheDocument();
    expect(screen.getByRole("status").textContent).toBe("/billing/refunds/dashboard?range=30");
  });
  it("a tab somebody may not open is not offered", () => {
    m.role = "finance_approver";
    at(page([tabs[0], { ...tabs[1], path: "/billing/payments/settings" }]), "/billing/refunds?tab=dashboard");
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByText("the list")).toBeInTheDocument();
  });
});

describe("353: insights say what changed, when, and where to look", () => {
  const today = new Date(2026, 11, 31);
  const opts = { field: "v", words: "refunded", format: (v) => `INR ${v}`, href: "/billing/refunds", today };
  it("compares the last two full months, never the month we are in", () => {
    const rows = [{ month: "2026-10", v: 500 }, { month: "2026-11", v: 400 }, { month: "2026-12", v: 3 }];
    expect(monthChange(rows, opts).text).toBe("INR 400 refunded in November, down 20% from October");
    expect(monthChange(rows, { ...opts, good: "up" }).tone).toBe("warning");
    expect(monthChange(rows, { ...opts, today: new Date(2027, 0, 5) }).text).toContain("in December, down 99.2% from November");
  });
  it("says nothing without two months to compare", () => {
    for (const rows of [undefined, [], [{ month: "2026-11", v: 400 }], [{ month: "2026-09", v: 1 }, { month: "2026-11", v: 4 }], [{ period: "Nov 30", key: "2026-11-30", v: 4 }]]) expect(monthChange(rows, opts)).toBeNull();
    expect(overdueCollected({ this_month: 4.8, last_month: null })).toBeNull();
    expect(overdueCollected(null)).toBeNull();
    expect(comingUp(0, "a", "b", 30)).toBeNull();
  });
  it("overdue money collected says both months", () => {
    expect(overdueCollected({ this_month: 4.8, last_month: 3.1 }, "/x").text).toBe("4.8% of overdue invoices collected so far this month (up from 3.1% last month)");
    expect(overdueCollected({ this_month: 0, last_month: 3.1 }, "/x")).toMatchObject({ tone: "warning", text: "0% of overdue invoices collected so far this month (down from 3.1% last month)" });
  });
  it("is a link, and the whole block is gone when there is nothing to say", () => {
    at(<BusinessInsights items={[comingUp(2, "contract ends", "contracts end", 30, "/billing/contracts")]} />);
    expect(screen.getByRole("link", { name: "2 contracts end in the next 30 days" })).toHaveAttribute("href", "/billing/contracts");
    cleanup(); const { container } = at(<BusinessInsights items={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("354: Stripe in plain words", () => {
  it("being checked means nothing to do; codes are never shown", () => {
    const s = stateInWords({ state: "RESTRICTED", disabled_reason: "requirements.pending_verification" });
    expect(s.help).toBe("Stripe is checking your company details. This usually takes 1–2 business days. Nothing to do now.");
    for (const reason of ["rejected.fraud", "requirements.past_due", "listed", "something.new"]) expect(stateInWords({ state: "RESTRICTED", disabled_reason: reason }).help).not.toContain(reason);
    expect(needsInWords(["external_account", "company.tax_id", "brand.new_code", "other.new_code"])).toEqual(["The bank account your money is paid into", "Your company's tax or registration number", "Another detail. Stripe's form shows you which one."]);
  });
});

describe("356 and 357: a company's own name and picture", () => {
  it("shows the logo, and its initials when there is none or it does not load", () => {
    const { container, rerender } = render(<CompanyMark name="Amazons India" logo="https://img.example.com/a.png" />);
    fireEvent.error(container.querySelector("img"));
    expect(screen.getByTestId("company-initials")).toHaveTextContent("AI");
    rerender(<CompanyMark name="Amazons" logo="" />);
    expect(screen.getByTestId("company-initials")).toHaveTextContent("AM");
  });
  it("never writes a placeholder as a name", () => {
    expect(companyLabel({ name: "AMAZONS India", legal_name: "NA", country_code: "IN" })).toBe("AMAZONS India (IN)");
    expect(companyLabel({ legal_name: "NA", display_name: "Amazons", country_code: "IN" })).toBe("Amazons (IN)");
    expect(companyLabel({ legal_name: "NA" })).toBe("Your company");
  });
});
