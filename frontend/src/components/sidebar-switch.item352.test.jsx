import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: { id: 1 } }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({}) }));
import { SidebarContent } from "./BillingShell";

const show = (role, path) => render(<MemoryRouter initialEntries={[path]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);
const half = (name) => within(screen.getByTestId("menu-switch")).getByRole("button", { name });
beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

/* Item 352 replaces the folding NAVIGATION heading of item 320: one switch, and only one half of the menu at a time. */
describe("item 352: Admin | Billing", () => {
  it.each([["org_admin", "/organization-admin/dashboard"], ["billing_admin", "/billing/workspace/dashboard"]])("%s starts in the half its page belongs to", (role, path) => {
    show(role, path);
    expect(half("Admin")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: "Customers" })).toBeNull();
    fireEvent.click(half("Billing"));
    expect(half("Billing")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Customers" })).toBeInTheDocument();
    cleanup(); show(role, "/billing/invoices");
    expect(half("Billing")).toHaveAttribute("aria-pressed", "true");
  });
  it.each(["finance_approver", "auditor", "super_admin"])("%s has no switch", (role) => {
    show(role, "/billing");
    expect(screen.queryByTestId("menu-switch")).toBeNull();
  });
  it("one group is open at a time", () => {
    show("org_admin", "/billing/invoices");
    fireEvent.click(screen.getByRole("button", { name: "Payments" }));
    expect(screen.getAllByRole("button").filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.textContent.trim())).toEqual(["Payments"]);
  });
  it("works without browser storage", () => {
    const blocked = () => { throw new Error("blocked"); };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    show("org_admin", "/billing/invoices");
    fireEvent.click(screen.getByRole("button", { name: "Payments" }));
    expect(screen.getByRole("link", { name: "Receivables" })).toBeInTheDocument();
    vi.restoreAllMocks();
  });
});
