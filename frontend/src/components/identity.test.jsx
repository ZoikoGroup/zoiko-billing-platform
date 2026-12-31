import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { displayNameOf, initialsOf, labelOf } from "../utils/userIdentity";

// One identity source: the header and the sidebar footer must show the same
// name, email and initials for the same session.

const m = vi.hoisted(() => ({ auth: {} }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../hooks/useCockpitStatus", () => ({ default: () => ({ openIncidents: 0, killSwitchEnabled: false }) }));
vi.mock("../service/billingConfigCache", () => ({
  loadGlobalBillingConfig: () => Promise.resolve({}),
  subscribeBillingConfigInvalidation: () => () => {},
}));
vi.mock("../service/orgAdminService", () => ({ getOrganizationDetails: () => Promise.resolve({}) }));
vi.mock("../service/notificationsService", () => ({ notificationsApi: { list: () => Promise.resolve([]), unreadCount: () => Promise.resolve({ count: 0 }) } }));

import TopBar from "./TopBar";
import { SidebarFooter } from "./BillingShell";

afterEach(() => cleanup());

const USER = { first_name: "Aila Nikhil", last_name: "Goud", email: "charan@example.test", role: "billing_admin" };

describe("identity helper", () => {
  it("builds name, label and initials from the profile (first/last name win over email)", () => {
    expect(displayNameOf(USER)).toBe("Aila Nikhil Goud");
    expect(initialsOf(USER)).toBe("AN");
    expect(labelOf({ email: "ch@x.test" })).toBe("ch@x.test");
    expect(initialsOf({ email: "ch@x.test" })).toBe("CH");
    expect(initialsOf({ name: "Ben Carter" })).toBe("BC");
  });
});

describe("header and footer agree", () => {
  it("both show the profile name and the same initials; header adds the email, footer the role", () => {
    m.auth = { user: USER, role: "billing_admin", logout: vi.fn() };
    render(<MemoryRouter><TopBar /><SidebarFooter /></MemoryRouter>);
    expect(screen.getAllByText("Aila Nikhil Goud").length).toBe(2);       // header + footer
    expect(screen.getAllByText("AN").length).toBe(2);                     // same initials, not "CH"
    expect(screen.getByTestId("topbar-email")).toHaveTextContent("charan@example.test");
    expect(screen.getByTestId("sidebar-footer")).toHaveTextContent(/Billing Admin/i);
  });

  it("footer shows the Zoiko Billing logo; collapsed shows the logo only", () => {
    m.auth = { user: USER, role: "billing_admin", logout: vi.fn() };
    const { rerender } = render(<MemoryRouter><SidebarFooter /></MemoryRouter>);
    expect(screen.getByTestId("sidebar-powered-by")).toHaveTextContent("Powered by Zoiko Billing");
    expect(screen.getByAltText("Zoiko Billing")).toHaveAttribute("src", "/zoiko-billing-logo-sm.png");
    rerender(<MemoryRouter><SidebarFooter collapsed /></MemoryRouter>);
    expect(screen.getByTestId("sidebar-powered-by")).not.toHaveTextContent("Powered by");
    expect(screen.getByAltText("Zoiko Billing")).toBeInTheDocument();
  });
});
