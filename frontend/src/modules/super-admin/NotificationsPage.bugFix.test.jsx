import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// Bug: "Notification is not showing how many notifications have come" for
// the Super Admin. The page had no unread count, no read state, no Unread
// filter and no "Mark all as read"; the bell badge counted only attention
// items opened since the last visit, and visiting the page zeroed it.

const svc = vi.hoisted(() => ({
  getPlatformNotifications: vi.fn(),
  markPlatformNotificationRead: vi.fn(),
  markAllPlatformNotificationsRead: vi.fn(),
}));
vi.mock("../../service/superAdminNotificationsService", () => svc);

const cc = vi.hoisted(() => ({ setNotificationUnreadCount: vi.fn() }));
vi.mock("../../context/CommandCenterContext", () => ({ useCommandCenter: () => cc }));
vi.mock("../../hooks/usePolling", () => ({ default: () => {} }));

const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useNavigate: () => mockNavigate };
});

import NotificationsPage from "./NotificationsPage";

const attention = {
  key: "attention:101", source: "attention", id: 101, title: "Database latency spike", body: "p95 above budget",
  severity: "p1", status: "open", occurrence_count: 1, link: "/super-admin/triage",
  created_at: new Date().toISOString(), read: false,
};
// Routine audit rows are no longer notifications (24 Dec 2026): the feed holds attention items and approvals.
const audit = {
  key: "role_change:7", source: "role_change", category: "approval", id: 7, status: "pending",
  title: "Role change waiting for your approval: tess@zoikogroup.com", body: "Grant Tax publisher",
  actor_email: "ops@example.com", link: "/super-admin/platform-roles", created_at: new Date().toISOString(), read: true,
};

function feed(overrides = {}) {
  return { items: [attention, audit], unread_count: 5, attention_unread: 1, audit_unread: 4, total: 9, window_days: 30, ...overrides };
}

const renderPage = () => render(<MemoryRouter><NotificationsPage /></MemoryRouter>);

describe("Super Admin NotificationsPage unread count", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows the unread count in the header and syncs the bell", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    renderPage();
    expect(await screen.findByTestId("unread-pill")).toHaveTextContent("5 unread");
    expect(screen.getByText("5 unread · 9 notifications")).toBeInTheDocument();
    expect(cc.setNotificationUnreadCount).toHaveBeenCalledWith(5);
    expect(screen.getByText("Database latency spike")).toBeInTheDocument();
    expect(screen.getByText("Open")).toBeInTheDocument();
  });

  it("shows an approval as waiting for you, with who asked, and says routine changes are on the Audit page", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    renderPage();
    expect(await screen.findByText("Role change waiting for your approval: tess@zoikogroup.com")).toBeInTheDocument();
    expect(screen.getByText(/Approval waiting for you · requested by ops@example\.com/)).toBeInTheDocument();
    expect(screen.queryByText(/Audit event/)).toBeNull();
    expect(screen.getByText(/Routine changes are on the Audit page/)).toBeInTheDocument();
  });

  it("caps the header count at 99+", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed({ unread_count: 250 }));
    renderPage();
    expect(await screen.findByTestId("unread-pill")).toHaveTextContent("99+ unread");
  });

  it("has All / Unread tabs and the Unread tab asks for unread items only", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    renderPage();
    await screen.findByText("Database latency spike");
    const tabs = screen.getByRole("tablist", { name: "Filter notifications" });
    const unreadTab = within(tabs).getByRole("tab", { name: /Unread/ });
    expect(unreadTab).toHaveTextContent("5");
    expect(within(tabs).getByRole("tab", { name: "All" })).toHaveAttribute("aria-selected", "true");

    svc.getPlatformNotifications.mockResolvedValue(feed({ items: [attention] }));
    fireEvent.click(unreadTab);
    await waitFor(() => expect(svc.getPlatformNotifications).toHaveBeenLastCalledWith({ unreadOnly: true, limit: 50 }));
    expect(unreadTab).toHaveAttribute("aria-selected", "true");
  });

  it("marks one read: row, header and bell update at once", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    svc.markPlatformNotificationRead.mockResolvedValue({ unread_count: 4, attention_unread: 0, audit_unread: 4 });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: 'Mark "Database latency spike" as read' }));

    expect(svc.markPlatformNotificationRead).toHaveBeenCalledWith("attention", 101);
    expect(await screen.findByTestId("unread-pill")).toHaveTextContent("4 unread");
    await waitFor(() => expect(cc.setNotificationUnreadCount).toHaveBeenLastCalledWith(4));
    expect(screen.queryByRole("button", { name: 'Mark "Database latency spike" as read' })).not.toBeInTheDocument();
  });

  it("opening an unread item marks it read and navigates to its source", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    svc.markPlatformNotificationRead.mockResolvedValue({ unread_count: 4 });
    renderPage();
    fireEvent.click(await screen.findByText("Database latency spike"));
    expect(mockNavigate).toHaveBeenCalledWith("/super-admin/triage");
    expect(svc.markPlatformNotificationRead).toHaveBeenCalledWith("attention", 101);
  });

  it("Mark all as read clears the header count and the bell", async () => {
    svc.getPlatformNotifications.mockResolvedValue(feed());
    svc.markAllPlatformNotificationsRead.mockResolvedValue({ unread_count: 0, attention_unread: 0, audit_unread: 0 });
    renderPage();
    await screen.findByText("Database latency spike");
    fireEvent.click(screen.getByRole("button", { name: /Mark all as read/ }));

    expect(await screen.findByText("All caught up")).toBeInTheDocument();
    expect(cc.setNotificationUnreadCount).toHaveBeenLastCalledWith(0);
    expect(screen.getByRole("button", { name: /Mark all as read/ })).toBeDisabled();
  });

  it("explains a missing triage.read capability", async () => {
    svc.getPlatformNotifications.mockRejectedValue(Object.assign(new Error("Forbidden"), { status: 403 }));
    renderPage();
    expect(await screen.findByRole("heading", { name: "No access to Notifications" })).toBeInTheDocument();
    expect(screen.getByText("Reliability Operator", { selector: "dt" })).toBeInTheDocument();
  });
});
