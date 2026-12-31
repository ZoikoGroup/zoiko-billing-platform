import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({}) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({}) }));
import { SidebarContent } from "./BillingShell";

const show = (role, path) => {
  render(<MemoryRouter initialEntries={[path]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);
  if (path === "/billing/approvals") fireEvent.click(screen.getByRole("button", { name: "Billing" }));      // Approvals is in the Admin half
};
const open = () => screen.queryAllByRole("button").filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.textContent.trim());
beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

describe("item 277: a page without a section keeps the menu useful", () => {
  it("an Org Admin sees Customers open on Approvals, then whatever was open last", () => {
    show("org_admin", "/billing/approvals");
    expect(open()).toEqual(["Customers"]);
    fireEvent.click(screen.getByRole("button", { name: "Products" }));
    expect(open()).toEqual(["Products"]);
    cleanup(); show("org_admin", "/billing/approvals");
    expect(open()).toEqual(["Products"]);
    cleanup(); show("org_admin", "/billing/invoices");                      // the page's own section, which is now the last one
    expect(open()).toEqual(["Invoicing"]);
    cleanup(); show("org_admin", "/billing/approvals");
    expect(open()).toEqual(["Invoicing"]);
  });
  it("closing it stays closed", () => {
    show("org_admin", "/billing/approvals");
    fireEvent.click(screen.getByRole("button", { name: "Customers" }));
    expect(open()).toEqual([]);
    cleanup(); show("org_admin", "/billing/approvals");
    expect(open()).toEqual([]);
  });
});
