import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Item 282: the name at the top right and the one at the bottom left open a menu with My profile and Sign out. A person edits
// their own name and phone; the role is not in the form and is never sent. Item 283: User Management is in the main menu.
const m = vi.hoisted(() => ({ auth: {}, patch: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => m.auth }));
vi.mock("../context/CommandCenterContext", () => ({ useCommandCenter: () => null }));
vi.mock("../service/api", () => ({ api: { patch: m.patch, get: vi.fn(() => new Promise(() => {})) } }));
vi.mock("../service/orgAdminService", () => ({ getOrganizationDetails: () => new Promise(() => {}), getMyOrganization: () => new Promise(() => {}) }));
vi.mock("../service/notificationsLive", () => ({
  useLiveNotifications: () => ({ unreadCount: 0, items: [], ready: true, status: "live", markRead: vi.fn(), markAllRead: vi.fn() }),
  onNewNotifications: () => () => {},
}));
vi.mock("../service/billingConfigCache", () => ({ loadGlobalBillingConfig: () => Promise.resolve({}), subscribeBillingConfigInvalidation: () => () => {} }));
vi.mock("../routePrefetch", () => ({ prefetchHandlers: () => ({}) }));

import { FOOTER_NAV_ITEMS, SidebarContent, SidebarFooter } from "./BillingShell";
import TopBar from "./TopBar";

const USER = { id: 4, first_name: "Lennox", last_name: "Admin", email: "lennox@example.com", phone: "", role: "org_admin" };
const show = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

beforeEach(() => {
  m.patch.mockReset().mockResolvedValue({ ...USER, first_name: "Lena" });
  m.auth = { user: USER, role: "org_admin", logout: vi.fn(), updateUser: vi.fn() };
});

describe("your account menu", () => {
  it.each([["the top right", <TopBar key="t" />, "Open account menu"], ["the bottom left", <SidebarFooter key="s" />, /Lennox Admin: open your account menu/]])(
    "%s: opens, edits your own name, and sends nothing about the role", async (_where, ui, button) => {
      show(ui);
      expect(screen.queryByText("My profile")).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: button }));
      fireEvent.click(screen.getByText("My profile"));
      const box = await screen.findByRole("dialog");
      expect(box).toHaveTextContent("lennox@example.com");
      expect(within(box).queryByRole("combobox")).toBeNull();
      fireEvent.change(within(box).getByLabelText(/First name/), { target: { value: "Lena" } });
      fireEvent.click(within(box).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(m.patch).toHaveBeenCalledWith("/api/auth/me/profile", { first_name: "Lena" }));
      await waitFor(() => expect(m.auth.updateUser).toHaveBeenCalledWith({ first_name: "Lena", last_name: "Admin", phone: "" }));
    });

  it("signs out from the bottom-left menu, and Escape closes it", () => {
    show(<SidebarFooter />);
    const open = () => fireEvent.click(screen.getByRole("button", { name: /open your account menu/ }));
    open();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    open();
    fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Sign out" }));
    expect(m.auth.logout).toHaveBeenCalled();
  });

  it("does not save a bad phone number", async () => {
    show(<SidebarFooter />);
    fireEvent.click(screen.getByRole("button", { name: /open your account menu/ }));
    fireEvent.click(screen.getByText("My profile"));
    const box = await screen.findByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Phone/), { target: { value: "12" } });
    fireEvent.click(within(box).getByRole("button", { name: "Save" }));
    expect(m.patch).not.toHaveBeenCalled();
  });
});

describe("User Management in the main menu (283)", () => {
  it("comes right after My Organization, once, and not in the footer", () => {
    show(<SidebarContent role="org_admin" />);
    fireEvent.click(screen.getByRole("button", { name: "Admin" }));
    const links = screen.getAllByRole("link").map((l) => l.textContent.trim());
    expect(links.filter((t) => t === "User Management")).toHaveLength(1);
    expect(links[links.indexOf("My Organization") + 1]).toBe("User Management");
    expect(FOOTER_NAV_ITEMS.map((i) => i.label)).not.toContain("User Management");
  });

  it("stays out of the Finance Approver's menu", () => {
    m.auth = { ...m.auth, role: "finance_approver" };
    show(<SidebarContent role="finance_approver" />);
    expect(screen.queryByRole("link", { name: "User Management" })).toBeNull();
  });
});
