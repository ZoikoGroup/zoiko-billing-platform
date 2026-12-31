import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// Pinned sidebar footer for every role: user card (initials, full name,
// role), Sign out, "Powered by Zoiko Billing". The navigation scrolls above
// it; collapsed shows icons only.

const m = vi.hoisted(() => ({ auth: {}, logout: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false }) }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}),
  subscribeBillingConfigInvalidation: () => () => {},
}));
vi.mock("./TopBar", () => ({ default: () => <header>topbar</header> }));
vi.mock("./TrialBanner", () => ({ default: () => null }));
vi.mock("./PrivilegedSessionBanner", () => ({ default: () => null }));
vi.mock("./TriageStrip", () => ({ default: () => null }));
vi.mock("./CommandPalette", () => ({ default: () => null }));
vi.mock("../modules/ai-assistant/AssistantPanel", () => ({ default: () => null }));
vi.mock("../routePrefetch", () => ({ prefetchHandlers: () => ({}) }));

import BillingShell, { SidebarFooter, SidebarContent } from "./BillingShell";

const USERS = {
  org_admin: { first_name: "Asha", last_name: "Rao", email: "asha@acme.test", role: "org_admin" },
  billing_admin: { name: "Ben Carter", email: "ben@acme.test", role: "billing_admin" },
  super_admin: { first_name: "Sam", last_name: "Lee", email: "sam@zoiko.test", role: "super_admin" },
};

function setRole(role) {
  m.auth = { user: USERS[role], role, logout: m.logout };
}

const renderAt = (ui, path = "/billing") => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/login" element={<p>login page</p>} />
      <Route path="*" element={ui} />
    </Routes>
  </MemoryRouter>,
);

beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); });
afterEach(() => cleanup());

describe("SidebarFooter", () => {
  it("shows initials, full name, role, Sign out and Powered by Zoiko Billing", () => {
    setRole("org_admin");
    renderAt(<SidebarFooter />);
    const footer = screen.getByTestId("sidebar-footer");
    expect(within(footer).getByText("AR")).toBeInTheDocument();
    expect(within(footer).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(footer).getByText("Organization Admin")).toBeInTheDocument();
    expect(within(footer).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(within(footer).getByAltText("Zoiko Billing")).toBeInTheDocument();
    expect(footer).toHaveTextContent(/Powered by/i);
  });

  it("collapsed: icons only (avatar and the sign-out icon), no text", () => {
    setRole("super_admin");
    renderAt(<SidebarFooter collapsed />);
    const footer = screen.getByTestId("sidebar-footer");
    expect(within(footer).getByText("SL")).toBeInTheDocument();
    expect(within(footer).queryByText("Sam Lee")).toBeNull();
    expect(within(footer).queryByText("Super Admin")).toBeNull();
    expect(footer).not.toHaveTextContent(/Powered by/i);
    expect(within(footer).getByRole("button", { name: "Sign out" })).toHaveTextContent("");
  });

  it("BUG-27: on phones the user and Sign out share a row and the repeated logos are hidden", () => {
    setRole("org_admin");
    renderAt(<SidebarContent role="org_admin" onNavigate={vi.fn()} />);
    const footer = screen.getByTestId("sidebar-footer");
    const signOut = within(footer).getByRole("button", { name: "Sign out" });
    expect(signOut.parentElement).toHaveClass("max-lg:flex");
    expect(signOut.parentElement).toContainElement(within(footer).getByText("Asha Rao"));
    expect(within(footer).getByAltText("Zoiko Billing")).toHaveClass("max-lg:hidden");
    const top = screen.getAllByAltText("Zoiko Billing").find((img) => !footer.contains(img));
    expect(top.closest("a")).toHaveClass("hidden", "lg:inline-flex");
  });

  it("Sign out logs out and goes to the login page", () => {
    setRole("billing_admin");
    renderAt(<SidebarFooter onNavigate={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(m.logout).toHaveBeenCalledTimes(1);
    expect(screen.getByText("login page")).toBeInTheDocument();
  });
});

describe.each(["org_admin", "billing_admin"])("%s sidebar", (role) => {
  it("pins the footer below the scrolling navigation", () => {
    setRole(role);
    const { container } = renderAt(<SidebarContent role={role} onNavigate={vi.fn()} />);
    const nav = container.querySelector(".sidebar-nav");
    const footer = screen.getByTestId("sidebar-footer");
    expect(nav).toHaveClass("overflow-y-auto");
    expect(nav.contains(footer)).toBe(false);          // the footer does not scroll with the menu
    expect(footer.parentElement).toBe(nav.parentElement); // sibling in the same flex column
    expect(nav.compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(footer).toHaveClass("shrink-0");
  });
});

describe.each(["org_admin", "billing_admin", "super_admin"])("%s in the real shell", (role) => {
  it("has the footer in the sidebar with the user's name and role", () => {
    setRole(role);
    renderAt(<BillingShell><p>page</p></BillingShell>, role === "super_admin" ? "/super-admin/dashboard" : "/billing");
    const aside = document.querySelector("aside");
    const footer = within(aside).getByTestId("sidebar-footer");
    expect(footer).toHaveTextContent(role === "billing_admin" ? "Ben Carter" : role === "org_admin" ? "Asha Rao" : "Sam Lee");
    expect(footer).toHaveTextContent(role === "billing_admin" ? "Billing Admin" : role === "org_admin" ? "Organization Admin" : "Super Admin");
    expect(within(footer).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(footer).toHaveTextContent("Powered by");
    expect(aside.querySelectorAll('[data-testid="sidebar-footer"]')).toHaveLength(1);
  });
});
