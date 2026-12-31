import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
const who = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1, role: who.role }, role: who.role, logout: vi.fn() }) }));
vi.mock("../api/client", async (actual) => ({ ...(await actual()), getStoredUser: () => ({ id: 1, role: who.role }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({}) }));
vi.mock("../service/api", async (actual) => ({ ...(await actual()), api: { get: () => new Promise(() => {}) } }));
vi.mock("../service/billingConfigCache", () => ({ loadGlobalBillingConfig: () => new Promise(() => {}), subscribeBillingConfigInvalidation: () => () => {} }));
import { SidebarContent } from "./BillingShell";

// Recorded from the sidebar on main just before #268 (commit 2a633c27): every item with its icon and address, in order.
const BEFORE = JSON.parse(readFileSync("src/components/sidebar-before-268.json", "utf8"));
const icon = (el) => [...(el.querySelector("svg")?.classList || [])].find((c) => c.startsWith("lucide-")) || "";
const START = { org_admin: "/organization-admin/dashboard", billing_admin: "/billing/workspace/dashboard", finance_approver: "/billing/my-work", auditor: "/billing" };

function readSidebar(Sidebar, role) {
  who.role = role;
  render(<MemoryRouter initialEntries={[START[role]]}><Sidebar role={role} onNavigate={() => {}} /></MemoryRouter>);
  const nav = screen.getByRole("navigation", { name: "Main navigation" });
  const line = (el) => `${el.textContent.trim()} | ${icon(el)}${el.getAttribute("href") ? ` | ${el.getAttribute("href")}` : ""}`;
  const seen = [];
  const top = [...nav.querySelectorAll("a, button, p")].filter((el) => !el.closest('[id^="nav-section-"]')).map((el) => [el.tagName, el.textContent.trim(), line(el)]);
  for (const [tag, name, text] of top) {
    seen.push(tag === "P" ? `# ${name}` : text);
    if (tag !== "BUTTON" || name === "Navigation") continue;
    const button = within(nav).getByRole("button", { name });
    if (button.getAttribute("aria-expanded") !== "true") fireEvent.click(button);
    seen.push(...[...document.getElementById(button.getAttribute("aria-controls")).querySelectorAll("a")].map((a) => `  ${line(a)}`));
  }
  return seen;
}
beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

// Item 372 changed one group, Payments, and nothing else (payments-menu.item372.test.jsx has that one).
const withoutPayments = (rows) => {
  const from = rows.findIndex((r) => r.startsWith("Payments |"));
  if (from < 0) return rows;
  const next = rows.findIndex((r, i) => i > from && !r.startsWith("  "));
  return [...rows.slice(0, from + 1), ...(next < 0 ? [] : rows.slice(next))];
};

describe("item 370: the sidebar is the one from before #268, but for the Payments group", () => {
  it.each(Object.keys(START))("%s has the same items, in the same order", (role) => {
    expect(withoutPayments(readSidebar(SidebarContent, role))).toEqual(withoutPayments(BEFORE[role]));
    expect(withoutPayments(BEFORE[role]).length).toBeGreaterThan(20);
  });
  it("there is no Admin | Billing switch", () => {
    for (const role of ["org_admin", "billing_admin"]) {
      readSidebar(SidebarContent, role);
      expect(screen.queryByTestId("menu-switch")).toBeNull();
      expect(screen.queryByRole("button", { name: "Admin" })).toBeNull();
      cleanup();
    }
  });
});
