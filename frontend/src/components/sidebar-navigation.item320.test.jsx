import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
let user = { id: 1 };
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user }) }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({}) }));
import { SidebarContent } from "./BillingShell";

const show = (role = "org_admin") => render(<MemoryRouter initialEntries={["/billing/approvals"]}><SidebarContent role={role} onNavigate={() => {}} /></MemoryRouter>);
const group = () => screen.getByRole("button", { name: "Navigation" });
const customers = () => screen.queryByRole("button", { name: "Customers" });
beforeEach(() => { window.localStorage.clear(); user = { id: 1 }; });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("item 320: the NAVIGATION group of an Org Admin", () => {
  it("is open for a new admin, and then stays as this person left it", () => {
    show();
    expect(group()).toHaveAttribute("aria-expanded", "true");
    expect(customers()).toBeInTheDocument();
    fireEvent.click(group());
    expect(group()).toHaveAttribute("aria-expanded", "false");
    expect(customers()).toBeNull();
    cleanup(); show();
    expect(customers()).toBeNull();
    cleanup(); user = { id: 2 }; show();                                      // somebody else on the same computer
    expect(customers()).toBeInTheDocument();
    cleanup(); user = { id: 1 }; show();
    fireEvent.click(group());
    cleanup(); show();
    expect(customers()).toBeInTheDocument();
  });
  it("works without browser storage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    show();
    expect(customers()).toBeInTheDocument();
    fireEvent.click(group());
    expect(customers()).toBeNull();
    fireEvent.click(group());
    expect(customers()).toBeInTheDocument();
  });
  it("other roles keep a plain heading", () => {
    show("billing_admin");
    expect(screen.queryByTestId("navigation-group")).toBeNull();
  });
});
