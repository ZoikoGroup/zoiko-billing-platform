import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// ORG-01: the notification bell used to always render a hardcoded orange
// "unread" dot regardless of whether any notification had ever been
// fetched (in fact nothing was ever fetched -- no onClick, no API call).
// That's a fabricated indicator, not a real one. This locks in the fix:
// no fake unread state, and the bell is a real link for org_admin and
// billing_admin -- the two roles whose org-scoped billing permissions the
// notifications feed (WorkspaceNotificationsPage) actually relies on. A
// billing_admin-only gate previously left org_admin -- the default landing
// role for /organization-admin/dashboard -- with a permanently disabled
// bell on their own home page (QA bug #41). super_admin links to its own
// platform-scoped feed (/super-admin/notifications).

vi.mock("../context/AuthContext", () => ({
  useAuth: vi.fn(),
}));
vi.mock("../context/CommandCenterContext", () => ({
  useCommandCenter: vi.fn(() => null),
}));
vi.mock("../service/orgAdminService", () => ({
  getOrganizationDetails: vi.fn(() => new Promise(() => {})),
  getMyOrganization: vi.fn(async () => ({ organization_name: "Amazons Ltd" })),
}));
const live = vi.hoisted(() => ({ state: { unreadCount: 0, items: [], ready: true, status: "live" } }));
vi.mock("../service/notificationsLive", () => ({
  useLiveNotifications: () => ({ ...live.state, markRead: vi.fn(), markAllRead: vi.fn() }),
  onNewNotifications: () => () => {},
}));

import { useAuth } from "../context/AuthContext";
import { useCommandCenter } from "../context/CommandCenterContext";
import TopBar from "./TopBar";

function renderTopBar() {
  return render(
    <MemoryRouter>
      <TopBar />
    </MemoryRouter>
  );
}

describe("TopBar notification icon", () => {
  it("never renders a fake unread indicator", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "org_admin", logout: vi.fn() });
    const { container } = renderTopBar();
    expect(container.querySelector(".bg-\\[\\#ff6b00\\]")).not.toBeInTheDocument();
  });

  it.each([
    ["billing_admin", "/billing/workspace/notifications"],
    ["org_admin", "/organization-admin/notifications"],
  ])("opens a live dropdown that links to the full feed for %s", (role, expectedHref) => {
    live.state = { unreadCount: 0, items: [], ready: true, status: "live" };
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role, logout: vi.fn() });
    renderTopBar();
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    const panel = screen.getByRole("dialog", { name: "Notifications" });
    expect(within(panel).getByText("You're all caught up")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /view all notifications/i })).toHaveAttribute("href", expectedHref);
  });

  it("links super_admin to the platform notifications feed", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "super_admin", logout: vi.fn() });
    renderTopBar();
    const link = screen.getByRole("link", { name: /notifications/i });
    expect(link).toHaveAttribute("href", "/super-admin/notifications");
  });

  it("shows the unread platform-notification count as a red badge for super_admin", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "super_admin", logout: vi.fn() });
    // attentionCounts no longer drives the bell: only the unread count does.
    useCommandCenter.mockReturnValue({ notificationUnreadCount: 3, attentionCounts: { total_open: 8, new_since: 0 } });
    renderTopBar();
    const link = screen.getByRole("link", { name: "Notifications (3 unread)" });
    expect(within(link).getByTestId("bell-badge")).toHaveTextContent("3");
    expect(within(link).getByTestId("bell-badge").className).toMatch(/bg-red-600/);
  });

  it("caps the super_admin badge at 99+", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "super_admin", logout: vi.fn() });
    useCommandCenter.mockReturnValue({ notificationUnreadCount: 340 });
    renderTopBar();
    expect(screen.getByTestId("bell-badge")).toHaveTextContent("99+");
  });

  it("shows no super_admin badge when nothing is unread or the count is unknown", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "super_admin", logout: vi.fn() });
    useCommandCenter.mockReturnValue({ notificationUnreadCount: null });
    renderTopBar();
    expect(screen.getByRole("link", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.queryByTestId("bell-badge")).not.toBeInTheDocument();
  });

  it("shows the live unread in-app notification count for org users", () => {
    live.state = { unreadCount: 2, ready: true, status: "live",
      items: [{ id: 9, kind: "payment_received", title: "Payment PAY-9 received", read: false, created_at: new Date().toISOString() }] };
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "org_admin", logout: vi.fn() });
    renderTopBar();
    const bell = screen.getByRole("button", { name: "Notifications (2 unread)" });
    expect(bell).toHaveTextContent("2");
    fireEvent.click(bell);
    expect(screen.getByText("Payment PAY-9 received")).toBeInTheDocument();
  });

  it("is an honestly disabled placeholder for a role with no notifications feed", () => {
    useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "some_other_role", logout: vi.fn() });
    renderTopBar();
    const button = screen.getByRole("button", { name: /notifications/i });
    expect(button).toBeDisabled();
    expect(screen.queryByRole("link", { name: /notifications/i })).not.toBeInTheDocument();
  });
});

describe("a Finance Approver's header (item 119)", () => {
  it("names the organization and the role, and has a working bell with the unread count", async () => {
    useAuth.mockReturnValue({ user: { id: 3, role: "finance_approver", email: "fa@example.com" }, role: "finance_approver", logout: vi.fn() });
    live.state = { ...live.state, unreadCount: 4, ready: true };
    renderTopBar();
    expect(await screen.findByText("Amazons Ltd")).toBeInTheDocument();
    expect(screen.getAllByText("Finance Approver").length).toBeGreaterThan(0);
    const bell = screen.getByRole("button", { name: /notifications/i });
    expect(bell).toBeEnabled();
    expect(bell).toHaveAccessibleName(/4/);
    live.state = { ...live.state, unreadCount: 0 };
  });
});

it("the AI assistant button has the assistant's own Z mark, with its dot", () => {
  useAuth.mockReturnValue({ user: { email: "a@b.com" }, role: "org_admin", logout: vi.fn() });
  const onOpen = vi.fn();
  render(<MemoryRouter><TopBar onAssistantClick={onOpen} /></MemoryRouter>);
  const button = screen.getByRole("button", { name: "Open AI Billing Assistant" });
  expect(button.querySelector("img")).toHaveStyle({ width: "30px" });
  fireEvent.click(button);
  expect(onOpen).toHaveBeenCalled();
});
